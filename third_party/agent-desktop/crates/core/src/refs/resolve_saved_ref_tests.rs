use std::sync::atomic::Ordering;

use super::test_support::{
    RuleAdapter, capture, capture_by, entry, node, resolve, tree_with, window,
};
use crate::{ErrorCode, locator::live_locator::ObservationRoot, refs::refs_test_support::HomeGuard};

#[test]
fn a_unique_live_match_resolves_through_a_positional_anchor() {
    let _guard = HomeGuard::new();
    let adapter = RuleAdapter::new(tree_with(vec![
        node("button", "Cancel"),
        node("button", "Run"),
    ]));

    let Ok(handle) = resolve(&adapter, &entry()) else {
        panic!("one live match must resolve");
    };

    assert_eq!(handle.downcast_ref::<&str>(), Some(&"anchor"));
    assert_eq!(adapter.counts(), (1, 2, 0, 1));
    let anchor = adapter
        .anchored
        .lock()
        .unwrap()
        .clone()
        .expect("anchor entry");
    assert_eq!(anchor.scope.path.as_slice(), [1]);
    assert_eq!(anchor.identity.name.as_deref(), Some("Run"));
}

#[test]
fn a_live_twin_refuses_as_ambiguous() {
    let _guard = HomeGuard::new();
    let adapter = RuleAdapter::new(tree_with(vec![
        node("button", "Run"),
        node("button", "Run"),
    ]));

    let Err(error) = resolve(&adapter, &entry()) else {
        panic!("a twin cannot be picked");
    };

    assert_eq!(error.code, ErrorCode::AmbiguousTarget);
    assert_eq!(error.details.unwrap()["kind"], "saved_ref_ambiguous");
    assert_eq!(adapter.anchors.load(Ordering::SeqCst), 0);
}

#[test]
fn a_landed_element_that_is_not_the_recorded_one_is_stale() {
    let _guard = HomeGuard::new();
    let mut adapter = RuleAdapter::new(tree_with(vec![node("button", "Run")]));
    adapter.landed = Some(node("button", "Cancel"));

    let Err(error) = resolve(&adapter, &entry()) else {
        panic!("the anchor landed a different element");
    };

    assert_eq!(error.code, ErrorCode::StaleRef);
    assert_eq!(error.details.unwrap()["kind"], "saved_ref_absent");
    assert_eq!(adapter.anchors.load(Ordering::SeqCst), 1);
}

/// A shell container is not in the window inventory, so the recorded window id
/// finds it only through the adapter's shell-surface seam.
#[test]
fn a_shell_surface_ref_reaches_its_container_without_the_window_inventory() {
    let _guard = HomeGuard::new();
    let mut adapter = RuleAdapter::new(tree_with(vec![node("button", "Run")]));
    adapter.windows.clear();
    adapter.shell = Some(window());
    let mut entry = entry();
    entry.source.source_window_id = Some("w-1".into());
    entry.source.source_surface = crate::SnapshotSurface::SystemTray;

    let Ok(handle) = resolve(&adapter, &entry) else {
        panic!("the shell container answers for its recorded id");
    };

    assert_eq!(handle.downcast_ref::<&str>(), Some(&"anchor"));
    assert_eq!(adapter.windows_listed.load(Ordering::SeqCst), 0);
}

/// A windowless app's ref resolves from its live process even after the app
/// opens a window, and a relaunched process makes it stale.
#[test]
fn a_process_owned_ref_follows_its_process_not_a_window() {
    let _guard = HomeGuard::new();
    let adapter = RuleAdapter::new(tree_with(vec![node("button", "Run")]));
    let mut entry = entry();
    entry.source.source_window_id = None;
    entry.source.source_window_title = Some(String::new());
    entry.process.process_instance = Some("test-instance".into());

    assert!(resolve(&adapter, &entry).is_ok());
    assert_eq!(adapter.windows_listed.load(Ordering::SeqCst), 0);

    entry.process.process_instance = Some("relaunched".into());
    let Err(error) = resolve(&adapter, &entry) else {
        panic!("a replaced process cannot answer for the ref");
    };
    assert_eq!(error.code, ErrorCode::StaleRef);
}

#[test]
fn a_removed_target_is_stale() {
    let _guard = HomeGuard::new();
    let adapter = RuleAdapter::new(tree_with(vec![node("button", "Cancel")]));

    let Err(error) = resolve(&adapter, &entry()) else {
        panic!("a removed target is stale");
    };

    assert_eq!(error.code, ErrorCode::StaleRef);
    let details = error.details.unwrap();
    assert_eq!(details["kind"], "saved_ref_absent");
    assert_eq!(details["complete"], true);
    assert_eq!(adapter.anchors.load(Ordering::SeqCst), 0);
}

#[test]
fn an_entry_not_unique_at_capture_is_refused_before_any_live_search() {
    let _guard = HomeGuard::new();
    let adapter = RuleAdapter::new(tree_with(vec![node("button", "Run")]));
    let mut entry = entry();
    entry.identity.proof = crate::IdentityProof::Unproven;

    let Err(error) = resolve(&adapter, &entry) else {
        panic!("an unproven ref must be refused");
    };

    assert_eq!(error.code, ErrorCode::AmbiguousTarget);
    assert_eq!(error.details.unwrap()["kind"], "identity_unproven");
    assert_eq!(adapter.counts(), (0, 0, 0, 0));
}

#[test]
fn a_twin_entry_is_refused_as_a_twin_before_any_live_search() {
    let _guard = HomeGuard::new();
    let adapter = RuleAdapter::new(tree_with(vec![node("button", "Run")]));
    let mut entry = entry();
    entry.identity.proof = crate::IdentityProof::Twins;

    let Err(error) = resolve(&adapter, &entry) else {
        panic!("a twin ref must be refused");
    };

    assert_eq!(error.code, ErrorCode::AmbiguousTarget);
    assert!(!error.message.contains("budget"));
    let suggestion = error.suggestion.as_deref().unwrap_or("");
    assert!(!suggestion.contains("--timeout-ms"));
    assert!(!suggestion.contains("mouse-click --xy"));
    assert_eq!(error.details.unwrap()["kind"], "identity_not_unique");
    assert_eq!(adapter.counts(), (0, 0, 0, 0));
}

#[test]
fn the_unproven_ref_error_names_the_budget_and_a_retry_that_can_work() {
    let mut entry = entry();
    entry.identity.proof = crate::IdentityProof::Unproven;

    let error = crate::refs::resolve_errors::identity_unproven(&entry);

    assert!(error.message.contains("within the snapshot budget"));
    let suggestion = error.suggestion.expect("the refusal carries a retry");
    assert!(suggestion.contains("larger --timeout-ms"));
    assert!(!suggestion.contains("--headed"));
    assert!(!suggestion.contains("headed mode"));
}

#[test]
fn an_element_token_goes_straight_to_the_adapter() {
    let _guard = HomeGuard::new();
    let adapter = RuleAdapter::new(tree_with(vec![]));
    let mut entry = entry();
    entry.identity.proof = crate::IdentityProof::Unproven;
    entry.identity.retained_object = Some("token:axtok1:page-7:node-3".into());

    let Ok(handle) = resolve(&adapter, &entry) else {
        panic!("a token is re-identified by the adapter");
    };

    assert_eq!(handle.downcast_ref::<&str>(), Some(&"strict"));
    assert_eq!(adapter.counts(), (0, 0, 1, 0));
}

#[test]
fn incomplete_evidence_never_resolves() {
    let _guard = HomeGuard::new();
    let mut truncated = node("scrollarea", "Feed");
    truncated.children_count = Some(2);
    let adapter = RuleAdapter::new(tree_with(vec![node("button", "Run"), truncated]));

    let Err(error) = resolve(&adapter, &entry()) else {
        panic!("an unread subtree hides a twin");
    };

    assert_eq!(error.code, ErrorCode::Timeout);
    assert_eq!(
        error.details.unwrap()["kind"],
        "resolution_identity_unknown"
    );
    assert_eq!(adapter.anchors.load(Ordering::SeqCst), 0);
}

#[test]
fn capture_and_resolution_agree_on_the_same_element() {
    let _guard = HomeGuard::new();
    let alone = tree_with(vec![node("button", "Run"), node("button", "Cancel")]);
    let captured = capture(alone.clone(), "Run");
    assert!(captured.identity.proof.is_unique());
    assert!(resolve(&RuleAdapter::new(alone), &captured).is_ok());

    let twinned = tree_with(vec![node("button", "Run"), node("button", "Run")]);
    let twin_captured = capture(twinned.clone(), "Run");
    assert_eq!(twin_captured.identity.proof, crate::IdentityProof::Twins);
    let refused = resolve(&RuleAdapter::new(twinned), &twin_captured);
    assert_eq!(
        refused.err().map(|error| error.code),
        Some(ErrorCode::AmbiguousTarget)
    );

    let renamed = tree_with(vec![node("button", "Cancel")]);
    let stale = resolve(&RuleAdapter::new(renamed), &captured);
    assert_eq!(
        stale.err().map(|error| error.code),
        Some(ErrorCode::StaleRef)
    );
}

fn land(
    adapter: &RuleAdapter,
    entry: &crate::RefEntry,
) -> Result<crate::NativeHandle, crate::AdapterError> {
    super::land_saved_ref(adapter, entry, crate::Deadline::standard().unwrap())
}

#[test]
fn a_confirmed_landing_skips_the_whole_window_count() {
    let _guard = HomeGuard::new();
    let adapter = RuleAdapter::new(tree_with(vec![node("button", "Run")]));

    land(&adapter, &entry()).expect("the recorded path lands the recorded element");

    assert_eq!(adapter.counts(), (0, 1, 0, 1));
}

#[test]
fn a_landing_that_does_not_confirm_falls_back_to_the_full_resolution() {
    let _guard = HomeGuard::new();
    let mut adapter = RuleAdapter::new(tree_with(vec![node("button", "Run")]));
    adapter.landed = Some(node("button", "Cancel"));

    let Err(error) = land(&adapter, &entry()) else {
        panic!("a different element sits at the recorded path");
    };

    assert_eq!(error.code, ErrorCode::StaleRef);
    assert_eq!(error.details.unwrap()["kind"], "saved_ref_absent");
    assert_eq!(adapter.observations.load(Ordering::SeqCst), 3);
    assert_eq!(adapter.anchors.load(Ordering::SeqCst), 2);
}

#[test]
fn a_provisional_landing_leaves_the_twin_verdict_to_the_full_resolution() {
    let _guard = HomeGuard::new();
    let adapter = RuleAdapter::new(tree_with(vec![
        node("button", "Run"),
        node("button", "Run"),
    ]));

    assert!(land(&adapter, &entry()).is_ok());
    let Err(error) = resolve(&adapter, &entry()) else {
        panic!("the full resolution counts the twin");
    };
    assert_eq!(error.code, ErrorCode::AmbiguousTarget);
}

#[test]
fn an_unproven_entry_is_never_landed_provisionally() {
    let _guard = HomeGuard::new();
    let adapter = RuleAdapter::new(tree_with(vec![node("button", "Run")]));
    let mut entry = entry();
    entry.identity.proof = crate::IdentityProof::Unproven;

    let Err(error) = land(&adapter, &entry) else {
        panic!("an unproven ref is refused");
    };

    assert_eq!(error.details.unwrap()["kind"], "identity_unproven");
    assert_eq!(adapter.counts(), (0, 0, 0, 0));
}

fn resolve_fast(
    adapter: &RuleAdapter,
    entry: &crate::RefEntry,
    fast: bool,
) -> Result<crate::NativeHandle, crate::AdapterError> {
    super::resolve_landing_mode(
        adapter,
        entry,
        crate::Deadline::standard().unwrap(),
        None,
        fast,
    )
    .map(|(handle, _)| handle)
}

#[test]
fn a_fast_resolution_skips_the_whole_window_count_when_the_landing_confirms() {
    let _guard = HomeGuard::new();
    let fast = RuleAdapter::new(tree_with(vec![node("button", "Run")]));
    resolve_fast(&fast, &entry(), true).expect("the recorded path lands the recorded element");
    assert_eq!(fast.counts(), (0, 1, 0, 1));

    let counted = RuleAdapter::new(tree_with(vec![node("button", "Run")]));
    resolve_fast(&counted, &entry(), false).expect("the full resolution finds it too");
    assert_eq!(counted.counts(), (1, 2, 0, 1));
}

#[test]
fn a_fast_resolution_whose_landing_does_not_confirm_takes_the_full_resolution() {
    let _guard = HomeGuard::new();
    let mut adapter = RuleAdapter::new(tree_with(vec![node("button", "Run")]));
    adapter.landed = Some(node("button", "Cancel"));

    let Err(error) = resolve_fast(&adapter, &entry(), true) else {
        panic!("a different element sits at the recorded path");
    };

    assert_eq!(error.code, ErrorCode::StaleRef);
    assert_eq!(adapter.observations.load(Ordering::SeqCst), 3);
    assert_eq!(adapter.anchors.load(Ordering::SeqCst), 2);
}

#[test]
fn a_fast_resolution_never_lands_an_unproven_or_twinned_capture() {
    let _guard = HomeGuard::new();
    let adapter = RuleAdapter::new(tree_with(vec![node("button", "Run")]));
    let mut unproven = entry();
    unproven.identity.proof = crate::IdentityProof::Unproven;
    let Err(error) = resolve_fast(&adapter, &unproven, true) else {
        panic!("an unproven ref is refused");
    };
    assert_eq!(error.details.unwrap()["kind"], "identity_unproven");
    assert_eq!(adapter.anchors.load(Ordering::SeqCst), 0);

    let twinned = RuleAdapter::new(tree_with(vec![
        node("button", "Run"),
        node("button", "Run"),
    ]));
    let captured = capture(twinned.observed.clone(), "Run");
    assert_eq!(captured.identity.proof, crate::IdentityProof::Twins);
    let Err(error) = resolve_fast(&twinned, &captured, true) else {
        panic!("a ref captured as a twin is refused");
    };
    assert_eq!(error.code, ErrorCode::AmbiguousTarget);
    assert_eq!(twinned.anchors.load(Ordering::SeqCst), 0);
}

fn rows(first: &str, second: &str) -> crate::AccessibilityNode {
    let mut one = node("group", first);
    one.children = vec![node("button", "Reply")];
    let mut two = node("group", second);
    two.children = vec![node("button", "Reply")];
    tree_with(vec![one, two])
}

/// The Reply of the second row: not unique in the window, so it is scoped by its row.
fn scoped_entry(tree: &crate::AccessibilityNode) -> crate::RefEntry {
    capture_by(tree.clone(), |entry| {
        entry.identity.name.as_deref() == Some("Reply")
            && entry
                .scope
                .chain
                .as_slice()
                .first()
                .is_some_and(|row| row.name.as_deref() == Some("News"))
    })
}

/// What a descent along the entry's path passes through, the window root first.
fn trail_for(tree: &crate::AccessibilityNode, entry: &crate::RefEntry) -> Vec<crate::LocatorEvidence> {
    let observed =
        crate::adapter::observed_tree(&ObservationRoot::Window(&window()), tree.clone()).unwrap();
    let mut nodes: Vec<_> = observed
        .nodes
        .iter()
        .filter(|node| entry.scope.path.as_slice().starts_with(node.path.as_slice()))
        .collect();
    nodes.sort_by_key(|node| node.path.len());
    nodes.iter().map(|node| node.evidence.clone()).collect()
}

#[test]
fn a_fast_resolution_lands_a_scoped_ref_whose_ancestors_are_on_the_path() {
    let _guard = HomeGuard::new();
    let tree = rows("Mail", "News");
    let entry = scoped_entry(&tree);
    assert_eq!(entry.scope.chain.len(), 1);
    let mut adapter = RuleAdapter::new(tree.clone());
    adapter.trail = Some(trail_for(&tree, &entry));

    resolve_fast(&adapter, &entry, true).expect("the row on the path scopes the element");

    assert_eq!(adapter.counts(), (0, 1, 0, 1));
}

#[test]
fn a_scoped_ref_whose_row_moved_takes_the_full_resolution() {
    let _guard = HomeGuard::new();
    let tree = rows("Mail", "News");
    let entry = scoped_entry(&tree);
    let moved = rows("Mail", "Other");
    let mut adapter = RuleAdapter::new(moved.clone());
    adapter.trail = Some(trail_for(&moved, &entry));

    let Err(_) = resolve_fast(&adapter, &entry, true) else {
        panic!("the element sits under another row now");
    };

    assert!(adapter.windows_listed.load(Ordering::SeqCst) >= 1);
}

#[test]
fn a_scoped_ref_is_never_landed_fast_without_a_trail() {
    let _guard = HomeGuard::new();
    let tree = rows("Mail", "News");
    let entry = scoped_entry(&tree);
    let adapter = RuleAdapter::new(tree);

    assert!(resolve_fast(&adapter, &entry, true).is_ok());
    assert!(adapter.windows_listed.load(Ordering::SeqCst) >= 1);
}

#[test]
fn a_chain_matches_only_one_ancestor_of_the_trail_in_order() {
    use crate::refs::resolve_saved_ref::saved_ref_landing::chain_on_trail;
    let _guard = HomeGuard::new();
    let tree = rows("Mail", "News");
    let entry = scoped_entry(&tree);
    let trail = trail_for(&tree, &entry);
    let chain = entry.scope.chain.as_slice();
    assert!(chain_on_trail(chain, &trail));

    let row = trail[trail.len() - 2].clone();
    let twinned = [&trail[..trail.len() - 1], &[row], &trail[trail.len() - 1..]].concat();
    assert!(!chain_on_trail(chain, &twinned), "two ancestors match the row");

    assert!(!chain_on_trail(chain, &trail[..trail.len() - 2]), "no ancestor matches");
    assert!(!chain_on_trail(chain, &[]), "no trail");

    let mut bare = (*chain[0]).clone();
    bare.name = None;
    bare.value = None;
    bare.description = None;
    bare.native_id = None;
    assert!(
        !chain_on_trail(&[std::sync::Arc::new(bare)], &trail),
        "a role alone does not tell one row from another"
    );
}

fn tokened(entry: &mut crate::RefEntry) {
    entry.identity.retained_object = Some("token:axtok1:page-7:node-3".into());
}

#[test]
fn a_dead_token_re_identifies_a_unique_ref_by_its_capture_proof() {
    let _guard = HomeGuard::new();
    let mut adapter = RuleAdapter::new(tree_with(vec![
        node("button", "Cancel"),
        node("button", "Run"),
    ]));
    adapter.dead_token = true;
    let mut entry = capture(adapter.observed.clone(), "Run");
    tokened(&mut entry);

    let Ok(handle) = resolve(&adapter, &entry) else {
        panic!("one live match must land after the token died");
    };

    assert_eq!(handle.downcast_ref::<&str>(), Some(&"anchor"));
    assert_eq!(adapter.counts().2, 1);
    let anchor = adapter.anchored.lock().unwrap().clone().expect("anchor");
    assert!(anchor.identity.retained_object.is_none());
}

#[test]
fn only_a_dead_token_fallback_reports_a_replacement_landing() {
    use crate::refs::ref_landing::RefLanding;
    use crate::refs::resolve_saved_ref::resolve_saved_ref_landing;
    let _guard = HomeGuard::new();
    for (dead, expected) in [
        (true, RefLanding::Replacement),
        (false, RefLanding::Original),
    ] {
        let mut adapter = RuleAdapter::new(tree_with(vec![
            node("button", "Cancel"),
            node("button", "Run"),
        ]));
        adapter.dead_token = dead;
        let mut entry = capture(adapter.observed.clone(), "Run");
        tokened(&mut entry);
        let (_, landing) =
            resolve_saved_ref_landing(&adapter, &entry, crate::Deadline::standard().unwrap(), None)
                .expect("lands");
        assert_eq!(landing, expected);
    }
}

#[test]
fn a_dead_token_on_a_role_only_proof_never_reaches_a_replacement() {
    let _guard = HomeGuard::new();
    let mut adapter = RuleAdapter::new(tree_with(vec![node("button", "Run")]));
    adapter.dead_token = true;
    let mut entry = entry();
    entry.identity.name = None;
    entry.identity.description = None;
    entry.identity.native_id = None;
    entry.identity.proof = crate::IdentityProof::Unique;
    tokened(&mut entry);

    let Err(refusal) = resolve(&adapter, &entry) else {
        panic!("a role-only proof cannot re-identify a replacement");
    };

    assert_eq!(refusal.code, ErrorCode::StaleRef);
    assert_eq!(refusal.details.expect("details")["reason"], "dead");
    assert_eq!(adapter.counts().1, 0);
}

#[test]
fn a_dead_token_with_no_live_match_is_stale_and_with_two_is_ambiguous() {
    let _guard = HomeGuard::new();
    let mut gone = RuleAdapter::new(tree_with(vec![node("button", "Cancel")]));
    gone.dead_token = true;
    let mut entry = entry();
    tokened(&mut entry);
    entry.identity.proof = crate::IdentityProof::Unique;
    let Err(stale) = resolve(&gone, &entry) else {
        panic!("no live match");
    };
    assert_eq!(stale.code, ErrorCode::StaleRef);

    let mut twins = RuleAdapter::new(tree_with(vec![
        node("button", "Run"),
        node("button", "Run"),
    ]));
    twins.dead_token = true;
    let Err(ambiguous) = resolve(&twins, &entry) else {
        panic!("two live matches");
    };
    assert_eq!(ambiguous.code, ErrorCode::AmbiguousTarget);
}

#[test]
fn a_dead_token_on_a_ref_not_unique_at_capture_stays_refused() {
    let _guard = HomeGuard::new();
    let mut adapter = RuleAdapter::new(tree_with(vec![node("button", "Run")]));
    adapter.dead_token = true;
    let mut entry = entry();
    tokened(&mut entry);
    entry.identity.proof = crate::IdentityProof::Twins;

    let Err(error) = resolve(&adapter, &entry) else {
        panic!("a twin at capture cannot be re-identified");
    };

    assert_eq!(error.code, ErrorCode::AmbiguousTarget);
    assert_eq!(adapter.anchors.load(Ordering::SeqCst), 0);
}
