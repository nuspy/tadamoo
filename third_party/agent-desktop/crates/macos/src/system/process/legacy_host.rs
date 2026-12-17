//! Stops command hosts that earlier agent-desktop versions left running.

use std::mem::{MaybeUninit, size_of};

use super::process_arguments::{
    PROC_UID_ONLY, argument_buffer, arguments, list_pids, read_arguments,
};

const HOST_MARKER: &[u8] = b"AGENT_DESKTOP_INTERNAL_COMMAND_HOST=1";
const HOST_SOCKET_PREFIX: &[u8] = b"AGENT_DESKTOP_INTERNAL_HOST_SOCKET=";
const CS_OPS_IDENTITY: u32 = 11;
const IDENTITY_BUFFER_LEN: usize = 512;
const BLOB_HEADER_LEN: usize = 8;

unsafe extern "C" {
    fn csops(
        pid: libc::pid_t,
        ops: u32,
        useraddr: *mut libc::c_void,
        usersize: usize,
    ) -> libc::c_int;
}

/// Stops this user's marked agent-desktop hosts. A host must have a legacy socket endpoint or no
/// command arguments, and its owner, start time and code-signing identity must be verifiable.
pub fn stop_legacy_command_hosts() {
    let uid = unsafe { libc::geteuid() };
    let own_pid = std::process::id() as libc::pid_t;
    let Some(mut buffer) = argument_buffer() else {
        return;
    };
    for pid in list_pids(PROC_UID_ONLY, uid).unwrap_or_default() {
        if pid <= 0 || pid == own_pid || !has_legacy_host_shape(pid, &mut buffer) {
            continue;
        }
        let Some(started_at) = process_start_time(pid, uid) else {
            continue;
        };
        if !is_agent_desktop(pid) {
            continue;
        }
        if has_legacy_host_shape(pid, &mut buffer)
            && process_start_time(pid, uid) == Some(started_at)
        {
            unsafe { libc::kill(pid, libc::SIGKILL) };
        }
    }
}

fn is_legacy_host(procargs: &[u8]) -> bool {
    let Some((argument_count, mut rest)) = arguments(procargs) else {
        return false;
    };
    for _ in 0..argument_count {
        let Some(end) = rest.iter().position(|byte| *byte == 0) else {
            return false;
        };
        rest = &rest[end + 1..];
    }
    let mut marked = false;
    let mut has_host_transport = argument_count == 1;
    while let Some(end) = rest.iter().position(|byte| *byte == 0) {
        let entry = &rest[..end];
        if entry.is_empty() {
            break;
        }
        marked |= entry == HOST_MARKER;
        has_host_transport |= entry
            .strip_prefix(HOST_SOCKET_PREFIX)
            .is_some_and(|path| !path.is_empty());
        if marked && has_host_transport {
            return true;
        }
        rest = &rest[end + 1..];
    }
    false
}

/// Whether a `CS_OPS_IDENTITY` blob names an agent-desktop build: an 8-byte big-endian magic and
/// length header followed by the NUL-terminated identifier.
fn blob_names_agent_desktop(blob: &[u8]) -> bool {
    let Some(identifier) = blob.get(BLOB_HEADER_LEN..) else {
        return false;
    };
    let Some(end) = identifier.iter().position(|byte| *byte == 0) else {
        return false;
    };
    let identifier = &identifier[..end];
    identifier == b"agent-desktop" || identifier.starts_with(b"agent_desktop-")
}

fn is_agent_desktop(pid: libc::pid_t) -> bool {
    let mut blob = [0u8; IDENTITY_BUFFER_LEN];
    let read = unsafe { csops(pid, CS_OPS_IDENTITY, blob.as_mut_ptr().cast(), blob.len()) };
    read == 0 && blob_names_agent_desktop(&blob)
}

fn process_start_time(pid: libc::pid_t, uid: libc::uid_t) -> Option<(u64, u64)> {
    let info = process_info(pid)?;
    (info.pbi_pid == pid as u32 && info.pbi_uid == uid && info.pbi_status != libc::SZOMB)
        .then_some((info.pbi_start_tvsec, info.pbi_start_tvusec))
}

fn process_info(pid: libc::pid_t) -> Option<libc::proc_bsdinfo> {
    let mut info = MaybeUninit::<libc::proc_bsdinfo>::zeroed();
    let size = size_of::<libc::proc_bsdinfo>() as i32;
    let read = unsafe {
        libc::proc_pidinfo(
            pid,
            libc::PROC_PIDTBSDINFO,
            0,
            info.as_mut_ptr().cast(),
            size,
        )
    };
    (read == size).then(|| unsafe { info.assume_init() })
}

fn has_legacy_host_shape(pid: libc::pid_t, buffer: &mut [u8]) -> bool {
    read_arguments(pid, buffer).is_some_and(is_legacy_host)
}

#[cfg(test)]
#[path = "legacy_host_tests.rs"]
mod tests;
