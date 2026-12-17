use super::{is_legacy_host, process_start_time};

const MARKER: &str = "AGENT_DESKTOP_INTERNAL_COMMAND_HOST=1";
const SOCKET: &str = "AGENT_DESKTOP_INTERNAL_HOST_SOCKET=/tmp/legacy.sock";

fn procargs(arguments: &[&str], environment: &[&str]) -> Vec<u8> {
    let mut buffer = (arguments.len() as i32).to_ne_bytes().to_vec();
    let mut path = b"/usr/local/bin/agent-desktop\0".to_vec();
    path.resize(path.len().next_multiple_of(8), 0);
    buffer.extend_from_slice(&path);
    for field in arguments.iter().chain(environment) {
        buffer.extend_from_slice(field.as_bytes());
        buffer.push(0);
    }
    buffer
}

#[test]
fn the_marker_counts_only_as_an_exact_environment_entry() {
    assert!(is_legacy_host(&procargs(
        &["agent-desktop", ""],
        &["HOME=/Users/a", MARKER, SOCKET]
    )));
    assert!(!is_legacy_host(&procargs(
        &["agent-desktop", MARKER],
        &["HOME=/Users/a", SOCKET]
    )));
    for entry in [
        "AGENT_DESKTOP_INTERNAL_COMMAND_HOST=0",
        "AGENT_DESKTOP_INTERNAL_COMMAND_HOST=1suffix",
        "OTHER=AGENT_DESKTOP_INTERNAL_COMMAND_HOST=1",
    ] {
        assert!(!is_legacy_host(&procargs(&["agent-desktop"], &[entry])));
    }
}

#[test]
fn an_empty_first_argument_keeps_the_environment_aligned() {
    assert!(is_legacy_host(&procargs(&["", "x"], &[MARKER, SOCKET])));
    assert!(!is_legacy_host(&procargs(
        &["", MARKER],
        &["HOME=/Users/a", SOCKET]
    )));
}

#[test]
fn a_command_with_only_the_host_marker_is_not_a_legacy_host() {
    assert!(!is_legacy_host(&procargs(
        &["agent-desktop", "version"],
        &[MARKER]
    )));
    assert!(is_legacy_host(&procargs(&["agent-desktop"], &[MARKER])));
    assert!(!is_legacy_host(&procargs(
        &["agent-desktop", "version"],
        &[MARKER, "AGENT_DESKTOP_INTERNAL_HOST_SOCKET="]
    )));
    assert!(is_legacy_host(&procargs(
        &["agent-desktop", "wait", "10000"],
        &[SOCKET, MARKER]
    )));
}

#[test]
fn malformed_argument_blocks_fail_closed() {
    assert!(!is_legacy_host(&[1, 0]));
    for count in [0, -1, i32::MAX] {
        let mut buffer = procargs(&["agent-desktop"], &[MARKER]);
        buffer[..4].copy_from_slice(&count.to_ne_bytes());
        assert!(!is_legacy_host(&buffer));
    }
    let mut truncated = procargs(&["agent-desktop"], &[MARKER]);
    truncated.pop();
    assert!(!is_legacy_host(&truncated));
}

#[test]
fn process_start_time_requires_the_process_owner() {
    let uid = unsafe { libc::geteuid() };
    let pid = std::process::id() as libc::pid_t;
    assert!(process_start_time(pid, uid).is_some());
    assert!(process_start_time(pid, uid ^ 1).is_none());
    if uid != 0 {
        assert!(process_start_time(1, uid).is_none());
    }
}
