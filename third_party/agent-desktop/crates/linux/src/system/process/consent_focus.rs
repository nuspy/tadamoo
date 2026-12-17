//! The application whose accessibility tree holds keyboard focus.

use std::collections::VecDeque;

use agent_desktop_core::{AdapterError, Deadline};

use crate::system::SharedBus;
use crate::system::registry::read_registry_query;
use crate::system::registry::registry_app::AppQuery;
use crate::system::within;
use crate::tree::vocabulary::states::{FOCUSED, StateBits};
use crate::tree::{AtspiElement, list_children, read_node};

const MAX_NODES: usize = 4_000;
const MAX_DEPTH: usize = 12;

/// The process id of the application with a FOCUSED node, when the
/// accessibility bus names one. Children carry focus in most toolkits, so the
/// whole tree is searched, not only its top-level frames.
pub(super) fn focused_app(deadline: Deadline) -> Result<Option<u32>, AdapterError> {
    let bus = SharedBus::default();
    let query = AppQuery {
        pid: None,
        select: &|_| true,
        enrich: false,
    };
    let apps = read_registry_query(&bus, &query, deadline)?.apps;
    let connection = bus.get(deadline)?;
    within(deadline, async {
        let mut seen = 0usize;
        for app in apps {
            let pid = app.root.pid();
            let mut queue = VecDeque::from([(
                app.root.bus_name().to_owned(),
                app.root.path().to_owned(),
                0usize,
            )]);
            while let Some((bus_name, path, depth)) = queue.pop_front() {
                if seen >= MAX_NODES {
                    return Ok(None);
                }
                seen += 1;
                let element = AtspiElement::new(bus_name.clone(), path, pid);
                let node = read_node(connection.inner(), &element).await?;
                if node
                    .traits
                    .states
                    .present()
                    .is_some_and(|states| StateBits::new(states).has(FOCUSED))
                {
                    return Ok(Some(pid));
                }
                if depth >= MAX_DEPTH {
                    continue;
                }
                for (child_bus, child_path) in list_children(connection.inner(), &element).await? {
                    queue.push_back((child_bus, child_path, depth + 1));
                }
            }
        }
        Ok(None)
    })
}
