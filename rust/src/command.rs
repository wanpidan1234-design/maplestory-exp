use std::sync::atomic::{AtomicU8, Ordering};

/// A request waiter may cancel at the deadline. Only the UI thread may start
/// execution. Once running, ownership stays with it through completion.
#[derive(Default)]
pub struct Command(AtomicU8);

const QUEUED: u8 = 0;
const RUNNING: u8 = 1;
const EXPIRED: u8 = 2;
const CANCELLED: u8 = 3;
const FINISHED: u8 = 4;

impl Command {
    fn transition(&self, from: u8, to: u8) -> bool {
        self.0
            .compare_exchange(from, to, Ordering::AcqRel, Ordering::Acquire)
            .is_ok()
    }

    pub fn start(&self) -> bool {
        self.transition(QUEUED, RUNNING)
    }
    pub fn expire(&self) -> bool {
        self.transition(QUEUED, EXPIRED)
    }
    pub fn cancel(&self) -> bool {
        self.transition(QUEUED, CANCELLED)
    }
    pub fn finish(&self) -> bool {
        self.transition(RUNNING, FINISHED)
    }
}
