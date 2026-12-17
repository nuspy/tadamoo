use std::time::Duration;

use agent_desktop_core::{AdapterError, Deadline, DeliverySemantics, ErrorCode};
use serde_json::json;

use crate::input::deliver::ensure_budget;
use crate::input::physical::target_world::LiveWorld;

use crate::system::ACCESSIBLE_INTERFACE;
use crate::system::{SharedBus, within};
use crate::tree::AtspiElement;
use crate::tree::call;
use crate::tree::properties::absence::Liveness;
use crate::tree::properties::absence::gone_error;
use crate::tree::vocabulary::states::{ACTIVE, StateBits};

/// Reads the frame's own `ACTIVE` state. `None` means the state set could not
/// be read, which is not the same as the frame being inactive.
pub(crate) fn frame_active(
    bus: &SharedBus,
    frame: &AtspiElement,
    deadline: Deadline,
) -> Result<Option<bool>, AdapterError> {
    let shared = bus.get(deadline)?;
    within(deadline, async {
        let (role, states) = futures_util::future::join(
            call(shared.inner(), frame, ACCESSIBLE_INTERFACE, "GetRole", &()),
            call(shared.inner(), frame, ACCESSIBLE_INTERFACE, "GetState", &()),
        )
        .await;
        let role = role.and_then(|reply| reply.body().deserialize::<u32>());
        let liveness = Liveness::of(role.as_ref().err());
        for error in [role.as_ref().err(), states.as_ref().err()]
            .into_iter()
            .flatten()
        {
            if crate::system::is_connection_failure(error) {
                return Err(crate::system::classify(error));
            }
            if let Some(error) = gone_error(error, liveness) {
                return Err(error);
            }
        }
        if role.is_err() {
            return Ok(None);
        }
        Ok(states
            .ok()
            .and_then(|reply| reply.body().deserialize::<Vec<u32>>().ok())
            .map(|words| active_of(&words)))
    })
}

pub(crate) fn active_of(states: &[u32]) -> bool {
    StateBits::new(states).has(ACTIVE)
}

const ACTIVE_BUDGET: Duration = Duration::from_millis(1500);
const ACTIVE_POLL: Duration = Duration::from_millis(50);

/// What one read of the frame's state asks of the poll that made it.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum Poll {
    Settled,
    PauseThenRead,
    Spent,
}

pub(crate) fn poll_reads(budget: Duration) -> u128 {
    budget.as_millis() / ACTIVE_POLL.as_millis()
}

pub(crate) fn poll_after(read: Option<bool>, attempt: u128, reads: u128) -> Poll {
    if read == Some(true) {
        Poll::Settled
    } else if attempt < reads {
        Poll::PauseThenRead
    } else {
        Poll::Spent
    }
}

pub(crate) fn poll_active(
    world: &LiveWorld<'_>,
    element: &AtspiElement,
    budget: Duration,
    deadline: Deadline,
) -> Result<Option<bool>, AdapterError> {
    let reads = poll_reads(budget);
    let mut attempt = 0;
    loop {
        ensure_budget(deadline)?;
        let read = world.frame_active(element, deadline)?;
        match poll_after(read, attempt, reads) {
            Poll::Settled | Poll::Spent => return Ok(read),
            Poll::PauseThenRead => world.pause(ACTIVE_POLL),
        }
        attempt += 1;
    }
}

/// The focus gate of one keyboard delivery. The first check waits for the
/// frame to become active and refuses the call before any key is sent; later
/// checks, made between chunks, read once and stop the delivery where it is.
pub(crate) struct ActiveGate<'a> {
    world: &'a LiveWorld<'a>,
    element: &'a AtspiElement,
    deadline: Deadline,
    checked: bool,
}

impl<'a> ActiveGate<'a> {
    pub(crate) fn new(
        world: &'a LiveWorld<'a>,
        element: &'a AtspiElement,
        deadline: Deadline,
    ) -> Self {
        Self {
            world,
            element,
            deadline,
            checked: false,
        }
    }

    pub(crate) fn check(&mut self) -> Result<(), AdapterError> {
        let first = !self.checked;
        self.checked = true;
        let budget = if first { ACTIVE_BUDGET } else { Duration::ZERO };
        let read = poll_active(self.world, self.element, budget, self.deadline)?;
        active_verdict(first, read)
    }
}

pub(crate) fn active_verdict(first: bool, read: Option<bool>) -> Result<(), AdapterError> {
    match read {
        Some(true) => Ok(()),
        read if first => Err(window_inactive(read)),
        _ => Err(window_lost()),
    }
}

pub(crate) fn window_inactive(read: Option<bool>) -> AdapterError {
    let cause = match read {
        Some(_) => "not_active",
        None => "unreadable",
    };
    AdapterError::new(
        ErrorCode::ActionFailed,
        "The target window could not be confirmed active, so no key was sent",
    )
    .with_suggestion(
        "A pending system dialog can hold the keyboard; dismiss it, or focus the window, then retry",
    )
    .with_details(json!({
        "check": "window_active",
        "cause": cause,
        "physical_delivery_started": false,
    }))
    .with_disposition(DeliverySemantics::not_delivered())
}

fn window_lost() -> AdapterError {
    AdapterError::new(
        ErrorCode::ActionFailed,
        "The target window could no longer be confirmed active while keys were being sent",
    )
    .with_suggestion("Focus the window again, then retry the remaining input")
    .with_details(json!({ "check": "window_active", "cause": "lost" }))
}

#[cfg(test)]
#[path = "frame_active_tests.rs"]
mod tests;
