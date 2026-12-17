//! Installs this platform's private-file operations inside the test process.
//!
//! The binary installs them in `run`, which the test harness never executes.
//! A unit test that points `AGENT_DESKTOP_HOME` at its own directory needs
//! them first: without an installed implementation, core has no owner check to
//! consult and refuses the root instead of assuming it is owned.

/// Installs the platform's private-file operations. The first call in a
/// process wins, so every test may call it.
pub(crate) fn install() {
    #[cfg(target_os = "windows")]
    let _ = agent_desktop_core::install_private_file_ops(Box::new(
        agent_desktop_windows::WindowsPrivateFile,
    ));
}
