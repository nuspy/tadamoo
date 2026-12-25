use agent_desktop_core::{AdapterError, ObservationRoot, SnapshotSurface};

use super::walker::{WalkBudget, WalkOutcome, walk_from_root};
use crate::tree::element::UIAElement;

#[cfg(target_os = "windows")]
mod imp {
    use crate::tree::automation::{UiaFailure, automation_client, failure_of, uia_error};
    use crate::tree::element::UIAElement;
    use crate::tree::name_evidence::read_label;
    use crate::tree::properties::read_set::ReadSet;
    use crate::tree::properties::{read_cached, read_live};
    use crate::tree::walk::cache::{build_walk_cache_request, policy_for_root};
    use crate::tree::walk::walker::{
        NodeKey, TreeSource, walk_identity_vocabulary, walk_node_evidence,
    };
    use agent_desktop_core::{AdapterError, Deadline};
    use uiautomation::UIAutomation;
    use uiautomation::core::{UICacheRequest, UITreeWalker};
    use uiautomation::types::ControlType;

    /// Whether two proxies address the same element.
    ///
    /// UI Automation hands back a new `IUIAutomationElement` per query, so
    /// asking the client is the only answer available. A free function because
    /// the enumeration walk and the ancestor climbs both need it, and a second
    /// copy is a second chance for the two to disagree.
    pub fn same_element(client: &UIAutomation, left: &UIAElement, right: &UIAElement) -> bool {
        client.compare_elements(&left.0, &right.0).unwrap_or(false)
    }

    /// The identity every cycle guard keys on: the runtime id when the provider
    /// publishes one, and otherwise the marker that sends the guard to
    /// [`same_element`].
    pub fn identity(node: &UIAElement) -> NodeKey {
        match node.0.get_runtime_id() {
            Ok(runtime_id) if !runtime_id.is_empty() => NodeKey::Runtime(runtime_id),
            _ => NodeKey::Unavailable,
        }
    }

    /// The production enumeration surface: the raw view walker, plus the cache
    /// request the provider class earned.
    pub struct UiaTreeSource {
        client: UIAutomation,
        walker: UITreeWalker,
        cache: Option<UICacheRequest>,
        read_set: ReadSet,
        /// Whether the root is Chromium/Electron provenance (the provenance
        /// gate): the transparent-wrapper depth skip must only fire under
        /// detected Chromium/WebView2 provenance, because the identical
        /// emptiness test would otherwise skip the anonymous `Group`/`Pane`
        /// containers native stacks are full of.
        chromium_provenance: bool,
        /// Whether the root's owning window is minimized, asked once per
        /// walk. Its descendants keep reporting a clear `IsOffscreen`, so the
        /// walk carries the window's truth into every node, as the live read
        /// does.
        owner_minimized: bool,
        /// Whether the rows of a list out of view stay closed
        /// (`AGENT_DESKTOP_VIEW_ROWS=1`): a list of thousands otherwise spends
        /// the whole deadline on cells nobody sees.
        view_rows: bool,
    }

    /// Whether a prefetched element is a list row, and if so whether it is out
    /// of view.
    fn row_offscreen(node: &UIAElement) -> Option<bool> {
        let kind = node.0.get_cached_control_type().ok()?;
        matches!(kind, ControlType::ListItem | ControlType::DataItem)
            .then(|| node.0.is_cached_offscreen().unwrap_or(false))
    }

    impl UiaTreeSource {
        pub fn for_root(root: &UIAElement) -> Result<Self, AdapterError> {
            Self::for_root_reading(root, false)
        }

        /// A source for a walk that resolves a saved ref (`identity_only`) or
        /// publishes a snapshot. `ReadSet::for_walk` alone chooses the set.
        pub fn for_root_reading(
            root: &UIAElement,
            identity_only: bool,
        ) -> Result<Self, AdapterError> {
            let client = automation_client()?;
            let chromium_provenance = crate::tree::chromium::is_chromium_root(root);
            let read_set = ReadSet::for_walk(identity_only, chromium_provenance);
            let walker = client
                .get_raw_view_walker()
                .map_err(|error| uia_error(&error, "open the raw view tree walker"))?;
            let cache = if policy_for_root(root).batches() {
                Some(build_walk_cache_request(&client, read_set.properties())?)
            } else {
                None
            };
            Ok(Self {
                client,
                walker,
                cache,
                read_set,
                chromium_provenance,
                owner_minimized: false,
                view_rows: std::env::var_os("AGENT_DESKTOP_VIEW_ROWS")
                    .is_some_and(|value| value == "1"),
            })
        }

        /// Asks once whether the root's owning window is minimized. A walk
        /// that reads no states has nothing to mark, and a window question
        /// that cannot be answered changes nothing.
        pub fn noting_owner_minimized(
            mut self,
            root: &UIAElement,
            deadline: Deadline,
            identity_only: bool,
        ) -> Self {
            self.owner_minimized = !identity_only
                && crate::tree::minimized::owning_window_minimized(root, deadline).unwrap_or(false);
            self
        }

        /// Prefetches the walk property set onto the caller's root.
        ///
        /// The root arrives from `ElementFromHandle` or from a stored ref, so
        /// it carries no cache of its own; without this the root alone would
        /// read `Unknown` for every property while its children read fine.
        pub fn prepare_root(&self, root: &UIAElement) -> Result<UIAElement, AdapterError> {
            match &self.cache {
                Some(request) => root
                    .0
                    .build_updated_cache(request)
                    .map(UIAElement::from)
                    .map_err(|error| {
                        uia_error(&error, "prefetch the properties of a root element")
                    }),
                None => Ok(root.clone()),
            }
        }
    }

    impl TreeSource for UiaTreeSource {
        type Node = UIAElement;

        fn first_child(&self, node: &UIAElement) -> Result<UIAElement, UiaFailure> {
            match &self.cache {
                Some(request) => self.walker.get_first_child_build_cache(&node.0, request),
                None => self.walker.get_first_child(&node.0),
            }
            .map(UIAElement::from)
            .map_err(|error| failure_of(&error))
        }

        fn next_sibling(&self, node: &UIAElement) -> Result<UIAElement, UiaFailure> {
            match &self.cache {
                Some(request) => self.walker.get_next_sibling_build_cache(&node.0, request),
                None => self.walker.get_next_sibling(&node.0),
            }
            .map(UIAElement::from)
            .map_err(|error| failure_of(&error))
        }

        fn refreshed(&self, node: &UIAElement) -> Result<UIAElement, UiaFailure> {
            match &self.cache {
                Some(request) => node
                    .0
                    .build_updated_cache(request)
                    .map(UIAElement::from)
                    .map_err(|error| failure_of(&error)),
                None => Ok(node.clone()),
            }
        }

        fn closed_row(&self, node: &UIAElement) -> bool {
            self.view_rows && row_offscreen(node) == Some(true)
        }

        fn row_in_view(&self, node: &UIAElement) -> bool {
            self.view_rows && row_offscreen(node) == Some(false)
        }

        fn identity(&self, node: &UIAElement) -> NodeKey {
            identity(node)
        }

        fn same_element(&self, left: &UIAElement, right: &UIAElement) -> bool {
            same_element(&self.client, left, right)
        }

        fn evidence(
            &self,
            node: &UIAElement,
        ) -> (
            crate::tree::properties::ElementProperties,
            agent_desktop_core::LocatorEvidence,
            u64,
        ) {
            let (properties, errors) = match &self.cache {
                Some(_) => read_cached(node, self.read_set.properties()),
                None => read_live(node),
            };
            let failed = u64::try_from(errors.len()).unwrap_or(u64::MAX);
            let label = read_label(node, self.cache.is_some());
            if self.read_set.reads_geometry_states_and_actions() {
                let (properties, evidence) =
                    walk_node_evidence(properties, &label, self.owner_minimized);
                return (properties, evidence, failed);
            }
            let vocabulary = walk_identity_vocabulary(&properties, &label);
            (
                properties.clone(),
                properties.locator_evidence(vocabulary),
                failed,
            )
        }

        fn is_web_wrapper(
            &self,
            _node: &UIAElement,
            properties: &crate::tree::properties::ElementProperties,
        ) -> bool {
            self.chromium_provenance && crate::tree::walk::wrapper::is_web_wrapper(properties)
        }
    }
}

#[cfg(not(target_os = "windows"))]
mod imp {
    use crate::tree::automation::{ERR_NONE, UiaFailure};
    use crate::tree::element::UIAElement;
    use crate::tree::properties::ElementProperties;
    use crate::tree::properties::element_properties::ResolvedVocabulary;
    use crate::tree::walk::walker::{NodeKey, TreeSource};
    use agent_desktop_core::AdapterError;

    /// Canned arm so the walk's entry point, and every module that calls it,
    /// compile and run on a non-Windows lane. It enumerates nothing, which is
    /// the exhaustion answer, so a walk here yields a single complete node.
    pub struct UiaTreeSource;

    impl UiaTreeSource {
        pub fn for_root(_root: &UIAElement) -> Result<Self, AdapterError> {
            Ok(Self)
        }

        pub fn for_root_reading(
            _root: &UIAElement,
            _identity_only: bool,
        ) -> Result<Self, AdapterError> {
            Ok(Self)
        }

        pub fn prepare_root(&self, root: &UIAElement) -> Result<UIAElement, AdapterError> {
            Ok(root.clone())
        }

        pub fn noting_owner_minimized(
            self,
            _root: &UIAElement,
            _deadline: agent_desktop_core::Deadline,
            _identity_only: bool,
        ) -> Self {
            self
        }
    }

    impl TreeSource for UiaTreeSource {
        type Node = UIAElement;

        fn first_child(&self, _node: &UIAElement) -> Result<UIAElement, UiaFailure> {
            Err(UiaFailure::Sentinel(ERR_NONE))
        }

        fn next_sibling(&self, _node: &UIAElement) -> Result<UIAElement, UiaFailure> {
            Err(UiaFailure::Sentinel(ERR_NONE))
        }

        fn identity(&self, _node: &UIAElement) -> NodeKey {
            NodeKey::Unavailable
        }

        fn same_element(&self, _left: &UIAElement, _right: &UIAElement) -> bool {
            false
        }

        fn evidence(
            &self,
            _node: &UIAElement,
        ) -> (
            crate::tree::properties::ElementProperties,
            agent_desktop_core::LocatorEvidence,
            u64,
        ) {
            (
                ElementProperties::default(),
                ElementProperties::default().locator_evidence(ResolvedVocabulary::unknown()),
                0,
            )
        }

        fn is_web_wrapper(
            &self,
            _node: &UIAElement,
            _properties: &crate::tree::properties::ElementProperties,
        ) -> bool {
            false
        }
    }
}

pub use imp::UiaTreeSource;

#[cfg(target_os = "windows")]
pub(crate) use super::walker_climb::{
    BudgetExpired, nearest_scroll_viewport, nearest_scroll_viewport_bounds, parent_step,
};
#[cfg(target_os = "windows")]
pub(crate) use imp::{identity, same_element};

/// Walks a live UI Automation subtree from an arbitrary root element.
///
/// The cache policy is chosen once, from the root's provider class, and the
/// root is prefetched to match it, so the whole walk reads through one
/// consistent mechanism.
pub fn walk_uia_subtree(
    root: &UIAElement,
    root_source: &ObservationRoot<'_>,
    surface: SnapshotSurface,
    budget: WalkBudget,
    identity_only: bool,
) -> Result<WalkOutcome, AdapterError> {
    let source = UiaTreeSource::for_root_reading(root, identity_only)?.noting_owner_minimized(
        root,
        budget.deadline,
        identity_only,
    );
    let prepared = source.prepare_root(root)?;
    walk_from_root(&source, &prepared, root_source, surface, budget)
}

#[cfg(test)]
#[path = "walker_source_tests.rs"]
mod tests;
