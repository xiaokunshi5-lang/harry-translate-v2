//! Win32 presentation of the Tauri subtitle window.

use tauri::WebviewWindow;

pub(super) fn set_overlay_visible(window: &WebviewWindow, visible: bool) -> Result<(), String> {
    if visible {
        window.show()
    } else {
        window.hide()
    }
    .map_err(|error| error.to_string())?;

    if window.is_visible().map_err(|error| error.to_string())? != visible {
        return Err("overlay_window_visibility_did_not_change".into());
    }
    Ok(())
}
