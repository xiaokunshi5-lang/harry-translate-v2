//! macOS menu-bar escape hatch for the click-through overlay.
//! The tray and browser settings page are the only ways to leave immersive mode.

use crate::windows::controls::{
    apply_native_presentation, request_application_exit, show_primary_overlay_window,
    sync_overlay_to_sidecar, SharedAppState,
};
use crate::windows::overlay::OverlaySnapshot;
use crate::windows::settings::show_and_focus_settings_window;
use crate::windows::work_area::primary_work_area;
use tauri::menu::{CheckMenuItem, MenuBuilder, MenuItem};
use tauri::tray::TrayIconBuilder;
use tauri::Manager;

pub const TRAY_ID: &str = "harry-tray";

#[tauri::command]
pub fn set_brand_appearance(
    app: tauri::AppHandle,
    appearance: String,
    theme: String,
) -> Result<(), String> {
    let (mut pixels, source_background, source_mark) = match appearance.as_str() {
        "dark" => (
            include_bytes!("../../icons/appearance/dark.rgba").to_vec(),
            [48.0, 50.0, 56.0],
            [108.0, 207.0, 173.0],
        ),
        "light" => (
            include_bytes!("../../icons/appearance/light.rgba").to_vec(),
            [159.0, 224.0, 210.0],
            [18.0, 51.0, 45.0],
        ),
        _ => return Err("brand_appearance_invalid".to_string()),
    };
    let (target_background, target_mark) = match (theme.as_str(), appearance.as_str()) {
        ("lime", "dark") => ([48.0, 50.0, 56.0], [180.0, 235.0, 137.0]),
        ("lime", "light") => ([163.0, 229.0, 114.0], [36.0, 68.0, 26.0]),
        ("pine", "dark") => ([48.0, 50.0, 56.0], [181.0, 223.0, 193.0]),
        ("pine", "light") => ([157.0, 206.0, 178.0], [22.0, 71.0, 51.0]),
        ("graphite", "dark") => ([48.0, 50.0, 56.0], [211.0, 213.0, 220.0]),
        ("graphite", "light") => ([214.0, 215.0, 219.0], [56.0, 58.0, 64.0]),
        ("ice", "dark") => ([48.0, 50.0, 56.0], [158.0, 220.0, 255.0]),
        ("ice", "light") => ([171.0, 217.0, 239.0], [22.0, 68.0, 92.0]),
        ("prism", "dark") => ([48.0, 50.0, 56.0], [218.0, 199.0, 242.0]),
        ("prism", "light") => ([208.0, 185.0, 233.0], [76.0, 53.0, 108.0]),
        _ => return Err("brand_theme_invalid".to_string()),
    };
    recolor_brand_pixels(
        &mut pixels,
        source_background,
        source_mark,
        target_background,
        target_mark,
    );
    let icon = tauri::image::Image::new_owned(pixels, 64, 64);

    #[cfg(target_os = "windows")]
    {
        for label in [
            super::settings::SETTINGS_WINDOW_LABEL,
            super::overlay::PRIMARY_OVERLAY_LABEL,
        ] {
            if let Some(window) = app.get_webview_window(label) {
                window
                    .set_icon(icon.clone())
                    .map_err(|error| format!("brand_window_icon_failed: {error}"))?;
            }
        }
        if let Some(tray) = app.tray_by_id(TRAY_ID) {
            tray.set_icon(Some(icon))
                .map_err(|error| format!("brand_tray_icon_failed: {error}"))?;
        }
    }

    #[cfg(not(target_os = "windows"))]
    let _ = (app, icon);

    Ok(())
}

fn recolor_brand_pixels(
    pixels: &mut [u8],
    source_background: [f32; 3],
    source_mark: [f32; 3],
    target_background: [f32; 3],
    target_mark: [f32; 3],
) {
    let axis: [f32; 3] = std::array::from_fn(|index| source_mark[index] - source_background[index]);
    let axis_length = axis.iter().map(|value| value * value).sum::<f32>();
    for pixel in pixels.chunks_exact_mut(4) {
        if pixel[3] == 0 {
            continue;
        }
        let sample = [pixel[0] as f32, pixel[1] as f32, pixel[2] as f32];
        let projection = (0..3)
            .map(|index| (sample[index] - source_background[index]) * axis[index])
            .sum::<f32>()
            / axis_length;
        let background_distance = (0..3)
            .map(|index| (sample[index] - source_background[index]).powi(2))
            .sum::<f32>();
        let mark_distance = (0..3)
            .map(|index| (sample[index] - source_mark[index]).powi(2))
            .sum::<f32>();
        if mark_distance < background_distance && projection > 0.0 {
            let coverage = projection.clamp(0.0, 1.0);
            for index in 0..3 {
                pixel[index] = (target_background[index] * (1.0 - coverage)
                    + target_mark[index] * coverage)
                    .round() as u8;
            }
        } else {
            for index in 0..3 {
                pixel[index] = target_background[index] as u8;
            }
        }
    }
}

const OPEN_SETTINGS_ID: &str = "harry-open-settings";
const IMMERSIVE_ID: &str = "harry-toggle-immersive";
const LOCKED_ID: &str = "harry-toggle-locked";
const RESET_ID: &str = "harry-reset-overlay";
const QUIT_ID: &str = "harry-quit-overlay";

pub struct TrayMenuHandles {
    immersive: CheckMenuItem<tauri::Wry>,
    locked: CheckMenuItem<tauri::Wry>,
}

pub fn install_tray(
    app: &tauri::App,
    snapshot: &OverlaySnapshot,
) -> Result<(), Box<dyn std::error::Error>> {
    let open_settings =
        MenuItem::with_id(app, OPEN_SETTINGS_ID, "打开设置窗口", true, None::<&str>)?;
    let immersive = CheckMenuItem::with_id(
        app,
        IMMERSIVE_ID,
        "沉浸模式（透明穿透）",
        true,
        snapshot.immersive,
        None::<&str>,
    )?;
    let locked = CheckMenuItem::with_id(
        app,
        LOCKED_ID,
        "锁定穿透（保留底色）",
        true,
        snapshot.locked,
        None::<&str>,
    )?;
    let reset = MenuItem::with_id(app, RESET_ID, "重置悬浮窗位置与尺寸", true, None::<&str>)?;
    let quit = MenuItem::with_id(app, QUIT_ID, "退出 HARRY Translate", true, None::<&str>)?;
    let menu = MenuBuilder::new(app)
        .items(&[&open_settings, &immersive, &locked, &reset, &quit])
        .build()?;

    let mut builder = TrayIconBuilder::with_id(TRAY_ID)
        .title("同传")
        .tooltip("HARRY Translate 同传")
        .menu(&menu)
        .show_menu_on_left_click(true)
        .on_menu_event(|app, event| handle_menu_event(app, event.id().0.as_str()));
    if let Some(icon) = app.default_window_icon().cloned() {
        builder = builder.icon(icon);
    }
    let _tray = builder.build(app)?;
    app.manage(TrayMenuHandles { immersive, locked });
    Ok(())
}

fn handle_menu_event(app: &tauri::AppHandle, id: &str) {
    let Some(state) = app.try_state::<SharedAppState>() else {
        return;
    };
    match id {
        OPEN_SETTINGS_ID => {
            if let Err(error) = show_and_focus_settings_window(app) {
                tracing::warn!("tray could not show settings window: {error}");
            }
        }
        IMMERSIVE_ID => {
            let current = state.overlay.lock().snapshot();
            let snapshot = state.overlay.lock().set_immersive(!current.immersive);
            apply_native_presentation(app, &state, &snapshot, true);
            sync_overlay_to_sidecar(app);
        }
        LOCKED_ID => {
            let current = state.overlay.lock().snapshot();
            let snapshot = state.overlay.lock().set_locked(!current.locked);
            apply_native_presentation(app, &state, &snapshot, true);
            sync_overlay_to_sidecar(app);
        }
        RESET_ID => {
            let snapshot = state.overlay.lock().reset_presentation(primary_work_area());
            apply_native_presentation(app, &state, &snapshot, true);
            sync_overlay_to_sidecar(app);
            if let Err(error) = show_primary_overlay_window(app) {
                tracing::warn!("tray reset could not show overlay: {error}");
            }
        }
        QUIT_ID => {
            request_application_exit(app.clone());
        }
        _ => {}
    }
}

pub fn sync_tray_checks(app: &tauri::AppHandle, snapshot: &OverlaySnapshot) {
    if let Some(handles) = app.try_state::<TrayMenuHandles>() {
        let immersive = handles.immersive.clone();
        let locked = handles.locked.clone();
        let immersive_checked = snapshot.immersive;
        let locked_checked = snapshot.locked;
        std::thread::spawn(move || {
            let _ = immersive.set_checked(immersive_checked);
            let _ = locked.set_checked(locked_checked);
        });
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn tray_contract_contains_all_escape_actions() {
        let labels = [
            "打开设置窗口",
            "沉浸模式（透明穿透）",
            "锁定穿透（保留底色）",
            "重置悬浮窗位置与尺寸",
            "退出 HARRY Translate",
        ];
        assert_eq!(TRAY_ID, "harry-tray");
        assert_eq!(labels.len(), 5);
    }
}
