use std::collections::hash_map::RandomState;
use std::fs::DirBuilder;
use std::hash::{BuildHasher, Hasher};
use std::io::ErrorKind;
use std::os::unix::fs::DirBuilderExt;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};

const COLLISION_ATTEMPTS: u32 = 32;

static NEXT_SCRATCH: AtomicU64 = AtomicU64::new(0);

/// A private temporary directory this process creates and removes when it drops.
pub(crate) struct ScratchDir {
    path: PathBuf,
}

impl ScratchDir {
    /// Creates a fresh 0700 directory under the system temporary directory.
    ///
    /// The name mixes the process id, a per-process counter and a random hash,
    /// and the directory is created atomically. A name that already exists is
    /// never accepted, so a directory another account pre-created cannot be
    /// taken over.
    pub(crate) fn new(label: &str) -> Self {
        Self::new_under(&std::env::temp_dir(), label)
    }

    pub(crate) fn new_under(base: &Path, label: &str) -> Self {
        let mut collisions = 0;
        loop {
            let path = scratch_path(base, label);
            match DirBuilder::new().mode(0o700).create(&path) {
                Ok(()) => return Self { path },
                Err(error)
                    if error.kind() == ErrorKind::AlreadyExists
                        && collisions < COLLISION_ATTEMPTS =>
                {
                    collisions += 1;
                }
                Err(error) => panic!("a private scratch directory: {error}"),
            }
        }
    }

    pub(crate) fn path(&self) -> &Path {
        &self.path
    }

    pub(crate) fn join(&self, name: impl AsRef<Path>) -> PathBuf {
        self.path.join(name)
    }

    pub(crate) fn into_path(self) -> PathBuf {
        let path = self.path.clone();
        std::mem::forget(self);
        path
    }
}

impl AsRef<std::ffi::OsStr> for ScratchDir {
    fn as_ref(&self) -> &std::ffi::OsStr {
        self.path.as_os_str()
    }
}

impl AsRef<Path> for ScratchDir {
    fn as_ref(&self) -> &Path {
        &self.path
    }
}

impl std::ops::Deref for ScratchDir {
    type Target = Path;

    fn deref(&self) -> &Path {
        &self.path
    }
}

impl Drop for ScratchDir {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.path);
    }
}

fn scratch_path(base: &Path, label: &str) -> PathBuf {
    let mut hasher = RandomState::new().build_hasher();
    hasher.write_u64(u64::from(std::process::id()));
    hasher.write_u64(NEXT_SCRATCH.fetch_add(1, Ordering::Relaxed));
    let pid = std::process::id();
    base.join(format!("ad-{label}-{pid}-{:016x}", hasher.finish()))
}
