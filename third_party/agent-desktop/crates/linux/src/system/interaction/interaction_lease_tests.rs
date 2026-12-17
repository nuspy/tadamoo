use crate::system::test_support::scratch_dir::ScratchDir;
use std::os::unix::fs::PermissionsExt;

use super::*;

#[test]
fn an_inherited_descriptor_must_be_a_nonnegative_integer() {
    assert_eq!(parse_fd("7").expect("a plain descriptor parses"), 7);
    for bad in ["-1", "x", ""] {
        let error = parse_fd(bad).expect_err("a malformed descriptor must be refused");
        assert_eq!(error.code, ErrorCode::InvalidArgs);
    }
}

#[test]
fn lock_root_selects_runtime_tmp_or_refuses() {
    let uid = unsafe { libc::geteuid() };
    let guard_root = ScratchDir::new("linux-lock-root");
    let root = guard_root.path().to_path_buf();
    let seats = root.join("seats");
    let run_user = root.join("run-user");
    let session = run_user.join(uid.to_string());
    std::fs::create_dir(&run_user).unwrap();

    assert_eq!(
        resolve_lock_root(&seats, &run_user, uid),
        LockRoot::SharedTmp
    );

    std::fs::create_dir(&seats).unwrap();
    assert_eq!(
        resolve_lock_root(&seats, &run_user, uid),
        LockRoot::MissingSession(session.clone())
    );

    std::fs::create_dir(&session).unwrap();
    std::fs::set_permissions(&session, std::fs::Permissions::from_mode(0o755)).unwrap();
    assert!(matches!(
        resolve_lock_root(&seats, &run_user, uid),
        LockRoot::InvalidRuntime(_)
    ));

    std::fs::set_permissions(&session, std::fs::Permissions::from_mode(0o700)).unwrap();
    assert_eq!(
        resolve_lock_root(&seats, &run_user, uid),
        LockRoot::UserRuntime(session.clone())
    );

    std::fs::remove_dir(&seats).unwrap();
    assert_eq!(
        resolve_lock_root(&seats, &run_user, uid),
        LockRoot::UserRuntime(session.clone())
    );

    std::fs::remove_dir(&session).unwrap();
    std::os::unix::fs::symlink(&root, &session).unwrap();
    assert!(matches!(
        resolve_lock_root(&seats, &run_user, uid),
        LockRoot::InvalidRuntime(_)
    ));

    std::fs::remove_dir_all(&root).unwrap();
}

#[test]
fn a_guest_locks_in_its_own_private_runtime_dir_and_never_the_host_root() {
    let uid = unsafe { libc::geteuid() };
    let guard_root = ScratchDir::new("linux-guest-lock-root");
    let root = guard_root.path().to_path_buf();
    let seats = root.join("seats");
    let run_user = root.join("run-user");
    std::fs::create_dir_all(run_user.join(uid.to_string())).expect("host root");
    std::fs::set_permissions(
        run_user.join(uid.to_string()),
        std::fs::Permissions::from_mode(0o700),
    )
    .expect("private host root");
    let guest = root.join("guest-private");
    std::fs::create_dir(&guest).expect("guest runtime");
    std::fs::set_permissions(&guest, std::fs::Permissions::from_mode(0o700)).expect("private");
    let open = root.join("guest-open");
    std::fs::create_dir(&open).expect("open runtime");
    std::fs::set_permissions(&open, std::fs::Permissions::from_mode(0o750)).expect("open");
    let missing = root.join("guest-missing");
    let select = |guest_flag: bool, runtime: Option<&Path>| {
        select_lock_root(guest_flag, runtime, &seats, &run_user, uid)
    };
    assert_eq!(
        select(true, Some(&guest)),
        LockRoot::UserRuntime(guest.clone())
    );
    assert!(matches!(
        select(true, Some(&open)),
        LockRoot::InvalidRuntime(_)
    ));
    assert!(matches!(
        select(true, Some(&missing)),
        LockRoot::InvalidRuntime(_)
    ));
    assert!(matches!(select(true, None), LockRoot::InvalidRuntime(_)));
    for runtime in [Some(guest.as_path()), Some(open.as_path()), None] {
        assert_eq!(
            select(false, runtime),
            LockRoot::UserRuntime(run_user.join(uid.to_string()))
        );
    }
}
