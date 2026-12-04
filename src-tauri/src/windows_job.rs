//! Windows job-object ownership for Tauri-launched Sidecar process trees.
//!
//! The Sidecar is a PyInstaller bootloader that owns the Python server and, on
//! the overlay path, a second native process. Closing the host-side stdin pipe
//! only asks a healthy Python process to shut down: it cannot run when the host
//! is terminated abruptly and it never reaches grandchildren. A job object
//! gives the kernel ownership instead. The job is created with
//! `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`, so closing the last handle - which the
//! kernel does for every handle when the host exits, including
//! `TerminateProcess` - terminates every process still assigned to the job.
//!
//! Descendants join the job by inheritance and cannot break away because the
//! job does not set `JOB_OBJECT_LIMIT_BREAKAWAY_OK`. Attached (externally
//! started) backends are never placed in a job; only children this host spawns
//! are owned.

use std::ffi::c_void;
use std::io;
use std::mem::size_of;
use std::os::windows::io::AsRawHandle;
use std::process::Child;

use windows_sys::Win32::Foundation::{CloseHandle, HANDLE};
use windows_sys::Win32::System::JobObjects::{
    AssignProcessToJobObject, CreateJobObjectW, JobObjectBasicProcessIdList,
    JobObjectExtendedLimitInformation, QueryInformationJobObject, SetInformationJobObject,
    TerminateJobObject, JOBOBJECT_BASIC_PROCESS_ID_LIST, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
};

/// Upper bound for one `JobObjectBasicProcessIdList` snapshot. A Sidecar tree
/// is the bootloader, the Python server and at most a handful of helpers.
const PROCESS_ID_LIST_CAPACITY: usize = 64;

/// A kernel job object that terminates its members when the last handle closes.
pub struct JobObject {
    handle: HANDLE,
}

// A job handle is a process-wide kernel handle with no thread affinity. The
// manager shares it between the Tauri thread and the child watcher, always
// behind its own mutex.
unsafe impl Send for JobObject {}
unsafe impl Sync for JobObject {}

impl JobObject {
    /// Create an unnamed, non-inheritable job with kill-on-close semantics.
    pub fn new_kill_on_close() -> io::Result<Self> {
        let handle = unsafe { CreateJobObjectW(std::ptr::null(), std::ptr::null()) };
        if handle.is_null() {
            return Err(io::Error::last_os_error());
        }
        let job = Self { handle };
        let mut limits = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
        limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        let configured = unsafe {
            SetInformationJobObject(
                job.handle,
                JobObjectExtendedLimitInformation,
                std::ptr::addr_of!(limits).cast::<c_void>(),
                size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
            )
        };
        if configured == 0 {
            return Err(io::Error::last_os_error());
        }
        Ok(job)
    }

    /// Assign an already-spawned child. Descendants it creates afterwards
    /// inherit job membership automatically.
    pub fn assign_child(&self, child: &Child) -> io::Result<()> {
        let assigned =
            unsafe { AssignProcessToJobObject(self.handle, child.as_raw_handle() as HANDLE) };
        if assigned == 0 {
            return Err(io::Error::last_os_error());
        }
        Ok(())
    }

    /// Terminate every process currently assigned to the job.
    pub fn terminate(&self, exit_code: u32) -> io::Result<()> {
        let terminated = unsafe { TerminateJobObject(self.handle, exit_code) };
        if terminated == 0 {
            return Err(io::Error::last_os_error());
        }
        Ok(())
    }

    /// Snapshot the process ids currently assigned to the job. Used by tests to
    /// prove that a grandchild inherited membership and was reaped.
    pub fn process_ids(&self) -> io::Result<Vec<u32>> {
        let mut buffer = vec![0usize; process_id_list_words()];
        let mut returned = 0u32;
        let queried = unsafe {
            QueryInformationJobObject(
                self.handle,
                JobObjectBasicProcessIdList,
                buffer.as_mut_ptr().cast::<c_void>(),
                (buffer.len() * size_of::<usize>()) as u32,
                &mut returned,
            )
        };
        if queried == 0 {
            return Err(io::Error::last_os_error());
        }
        let list = buffer.as_ptr().cast::<JOBOBJECT_BASIC_PROCESS_ID_LIST>();
        let count =
            unsafe { (*list).NumberOfProcessIdsInList as usize }.min(PROCESS_ID_LIST_CAPACITY);
        let ids = unsafe { (*list).ProcessIdList.as_ptr() };
        Ok((0..count)
            .map(|index| unsafe { *ids.add(index) } as u32)
            .collect())
    }
}

fn process_id_list_words() -> usize {
    let header = size_of::<JOBOBJECT_BASIC_PROCESS_ID_LIST>() - size_of::<usize>();
    (header + PROCESS_ID_LIST_CAPACITY * size_of::<usize>()).div_ceil(size_of::<usize>())
}

impl Drop for JobObject {
    fn drop(&mut self) {
        // Closing the last handle triggers kill-on-close for any member that is
        // still alive, which is what makes an abrupt host exit safe.
        unsafe {
            CloseHandle(self.handle);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::windows::process::CommandExt;
    use std::process::{Command, Stdio};
    use std::thread;
    use std::time::{Duration, Instant};
    use windows_sys::Win32::System::Threading::{
        OpenProcess, WaitForSingleObject, CREATE_NO_WINDOW,
    };

    const SYNCHRONIZE: u32 = 0x0010_0000;

    fn spawn_disposable_tree() -> Child {
        // `cmd.exe` stays alive while it waits for the `ping` grandchild.
        Command::new("cmd.exe")
            .args(["/C", "ping -n 120 127.0.0.1"])
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .creation_flags(CREATE_NO_WINDOW)
            .spawn()
            .expect("spawn disposable child tree")
    }

    fn wait_for_job_members(job: &JobObject, minimum: usize) -> Vec<u32> {
        let deadline = Instant::now() + Duration::from_secs(20);
        loop {
            let ids = job.process_ids().expect("query job process list");
            if ids.len() >= minimum {
                return ids;
            }
            assert!(
                Instant::now() < deadline,
                "job never contained {minimum} processes; saw {ids:?}"
            );
            thread::sleep(Duration::from_millis(50));
        }
    }

    fn wait_until_dead(pid: u32, timeout: Duration) -> bool {
        let deadline = Instant::now() + timeout;
        loop {
            let handle = unsafe { OpenProcess(SYNCHRONIZE, 0, pid) };
            if handle.is_null() {
                return true;
            }
            let status = unsafe { WaitForSingleObject(handle, 0) };
            unsafe {
                CloseHandle(handle);
            }
            if status == 0 {
                return true;
            }
            if Instant::now() >= deadline {
                return false;
            }
            thread::sleep(Duration::from_millis(50));
        }
    }

    #[test]
    fn closing_the_job_handle_terminates_child_and_grandchild() {
        let mut child = spawn_disposable_tree();
        let job = JobObject::new_kill_on_close().expect("create job");
        job.assign_child(&child).expect("assign child");
        let ids = wait_for_job_members(&job, 2);
        assert!(ids.contains(&child.id()), "job must own the direct child");

        // The kernel closes this handle on abrupt host termination.
        drop(job);

        for pid in &ids {
            assert!(
                wait_until_dead(*pid, Duration::from_secs(10)),
                "pid {pid} survived job-handle close"
            );
        }
        let _ = child.wait();
    }

    #[test]
    fn terminating_the_job_kills_the_tree_with_the_requested_code() {
        let mut child = spawn_disposable_tree();
        let job = JobObject::new_kill_on_close().expect("create job");
        job.assign_child(&child).expect("assign child");
        let ids = wait_for_job_members(&job, 2);

        job.terminate(7).expect("terminate job");
        let status = child.wait().expect("reap direct child");
        assert_eq!(
            status.code(),
            Some(7),
            "job termination code must propagate"
        );
        for pid in &ids {
            assert!(
                wait_until_dead(*pid, Duration::from_secs(10)),
                "pid {pid} survived explicit job termination"
            );
        }
    }

    #[test]
    fn assigning_an_already_exited_child_is_rejected() {
        let mut child = Command::new("cmd.exe")
            .args(["/C", "exit 0"])
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .creation_flags(CREATE_NO_WINDOW)
            .spawn()
            .expect("spawn short-lived child");
        child.wait().expect("reap short-lived child");

        let job = JobObject::new_kill_on_close().expect("create job");
        assert!(
            job.assign_child(&child).is_err(),
            "assigning a terminated process must not report success"
        );
    }
}
