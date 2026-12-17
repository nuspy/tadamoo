use crate::tree::properties::property_ids::TreeProperty;
use crate::tree::test_support::text;
use crate::tree::walk::walker_fake::{FakeTree, budget, walk};

const STALE: &str = "lsass.exe";
const FRESH: &str = "conhost.exe";

fn named(
    node: i32,
    name: &str,
) -> (
    i32,
    [(TreeProperty, crate::tree::properties::PropertyOutcome); 1],
) {
    (node, [(TreeProperty::Name, text(name))])
}

fn walked_names(fake: &FakeTree) -> Vec<Option<String>> {
    let root = walk(fake, budget(10))
        .tree
        .into_accessibility_tree()
        .expect("a complete walk projects");
    root.children
        .iter()
        .map(|child| child.identity.name.clone())
        .collect()
}

fn list_of_rows() -> FakeTree {
    let (row, stale) = named(2, STALE);
    let (leaf, leaf_reads) = named(3, "leaf");
    let (fresh_row, fresh) = named(12, FRESH);
    let (_, fresh_leaf) = named(13, FRESH);
    FakeTree::default()
        .with_children(1, &[row, leaf])
        .with_children(row, &[4])
        .reading(row, &stale)
        .reading(leaf, &leaf_reads)
        .reading(fresh_row, &fresh)
        .reading(13, &fresh_leaf)
        .refreshing_to(row, fresh_row)
        .refreshing_to(leaf, 13)
}

/// The identity a row publishes comes from the read made right after its cells
/// were read, not from the earlier sibling enumeration that found it.
#[test]
fn a_row_with_cells_publishes_the_read_made_beside_its_cells() {
    let names = walked_names(&list_of_rows());
    assert_eq!(names[0].as_deref(), Some(FRESH));
}

#[test]
fn a_leaf_keeps_the_read_its_enumeration_made() {
    let names = walked_names(&list_of_rows());
    assert_eq!(names[1].as_deref(), Some("leaf"));
}

#[test]
fn a_row_that_cannot_be_read_again_reports_the_fault_and_omits_stale_identity() {
    let (row, stale) = named(2, STALE);
    let fake = FakeTree::default()
        .with_children(1, &[row])
        .with_children(row, &[3])
        .reading(row, &stale)
        .failing_to_refresh(row);
    let outcome = walk(&fake, budget(10));
    let failure = outcome
        .failures
        .first()
        .expect("refresh failure must be recorded");
    assert_eq!(failure.details.as_ref().unwrap()["axis"], "refresh");
    let (root, complete, _) = outcome
        .tree
        .into_accessibility_tree_partial()
        .expect("partial walk projects");
    assert!(!complete);
    assert!(
        root.children
            .iter()
            .all(|child| child.identity.name.as_deref() != Some(STALE))
    );
}
