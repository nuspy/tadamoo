use std::sync::Arc;

use crate::{
    AdapterError, Deadline, IdentityMatch, LocatorEvidence, NativeHandle, RefEntry,
    RefEntryIdentity,
    adapter::PlatformAdapter,
    locator::live_locator::ObservationRoot,
    refs::ref_full_predicate::FullPredicate,
    refs::ref_identity::element_token,
    refs::ref_landing::RefLanding,
    refs::ref_live_predicate::LivePredicate,
    refs::resolve_saved_ref::{confirm_landed, confirm_landed_element, resolve_saved_ref_landing},
};

/// Lands a tokenless saved ref at its recorded path and confirms the landed
/// element against the full predicate, skipping the whole-window count.
///
/// The count is what proves the ref still unique, so this handle may only feed
/// a wait that runs a full [`resolve_saved_ref`] under the interaction lease
/// before acting, or a presentation that never acts, such as placing the cursor
/// overlay. A landing that fails or does not confirm falls back to the full
/// resolution, so a moved, missing or twinned element gets the same verdict
/// either way and only the common case is cheaper.
/// Lands a tokenless saved ref at its recorded path and confirms the landed
/// element against the full predicate, skipping the whole-window count, and says whether the handle comes from a full
/// resolution, which counted the live matches, rather than from a landing.
pub(crate) fn land_saved_ref_counted(
    adapter: &dyn PlatformAdapter,
    entry: &RefEntry,
    deadline: Deadline,
) -> Result<(NativeHandle, bool, RefLanding), AdapterError> {
    if let Some(handle) = try_fast_landing(adapter, entry, deadline) {
        return Ok((handle, false, RefLanding::Original));
    }
    resolve_saved_ref_landing(adapter, entry, deadline, None)
        .map(|(handle, landing)| (handle, true, landing))
}

/// The landing without the window count: a tokenless ref that was unique at
/// capture lands at its recorded path, and the landed element is confirmed
/// against the full recorded predicate. A ref scoped by a chain of ancestors
/// also needs each ancestor of the chain to be one of the elements the descent
/// passed through, in order. `None` when any step does not hold, so the caller
/// runs the full resolution.
pub(crate) fn try_fast_landing(
    adapter: &dyn PlatformAdapter,
    entry: &RefEntry,
    deadline: Deadline,
) -> Option<NativeHandle> {
    if element_token(entry).is_some() || !entry.identity.proof.is_unique() {
        return None;
    }
    if entry.scope.chain.is_empty() {
        let handle = adapter.resolve_locator_anchor(entry, None, deadline).ok()?;
        confirm_landed_element(adapter, entry, &handle, deadline).ok()?;
        return Some(handle);
    }
    let (handle, trail) = adapter.resolve_locator_trail(entry, deadline).ok()?;
    if !chain_on_trail(entry.scope.chain.as_slice(), &trail) {
        return None;
    }
    confirm_landed_element(adapter, entry, &handle, deadline).ok()?;
    Some(handle)
}

/// Whether every identity of a scope chain, nearest first, is matched by one
/// element of the trail, each above the one before it. The trail is the
/// descent's own, root first and the landed element last, which is not part of
/// any chain. An identity that records only a role, one that no trail element
/// matches, one that two match, and one whose match cannot be read all refuse.
pub(crate) fn chain_on_trail(
    chain: &[Arc<RefEntryIdentity>],
    trail: &[LocatorEvidence],
) -> bool {
    let mut above = trail.len().saturating_sub(1);
    for identity in chain {
        let predicate = FullPredicate::of_identity(identity);
        if predicate.mask() == 0 {
            return false;
        }
        let mut found = None;
        for (index, evidence) in trail.iter().enumerate().take(above) {
            match predicate.compare(&LivePredicate::observed(evidence)) {
                IdentityMatch::Match if found.is_some() => return false,
                IdentityMatch::Match => found = Some(index),
                IdentityMatch::Unknown => return false,
                IdentityMatch::NoMatch => {}
            }
        }
        let Some(index) = found else {
            return false;
        };
        above = index;
    }
    true
}

/// Whether a ref resolves by its landing alone, without the whole-window
/// count (`AGENT_DESKTOP_FAST_REFS=1`). Off by default: the count is what
/// refuses a ref that became ambiguous after its capture.
pub(crate) fn fast_refs_enabled() -> bool {
    std::env::var_os("AGENT_DESKTOP_FAST_REFS").is_some_and(|value| value == "1")
}

/// The check an action makes under the interaction lease on a handle it
/// resolved before taking it: the element is still live and still matches the
/// recorded predicate. It reads the one element and does not count the window
/// again, so a slow whole-window read never runs while the lease is held.
pub(crate) fn confirm_resolved_under_lease(
    adapter: &dyn PlatformAdapter,
    entry: &RefEntry,
    handle: &NativeHandle,
    deadline: Deadline,
    lease: &crate::InteractionLease,
) -> Result<(), AdapterError> {
    let root = ObservationRoot::Element {
        handle,
        entry,
        root_ref: None,
    };
    confirm_landed(adapter, entry, root, deadline, Some(lease))
}
