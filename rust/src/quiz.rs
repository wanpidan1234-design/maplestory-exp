//! Generation tokens invalidate asynchronous results when the selection changes.
#[derive(Default)]
pub struct Quiz<T> {
    generation: u64,
    pub result: Option<T>,
}

impl<T> Quiz<T> {
    pub fn generation(&self) -> u64 {
        self.generation
    }

    pub fn clear(&mut self) -> Option<u64> {
        let next = self.generation.checked_add(1)?;
        self.result = None;
        self.generation = next;
        Some(next)
    }

    pub fn accept(&mut self, generation: u64, result: T) -> bool {
        if generation != self.generation {
            return false;
        }
        self.result = Some(result);
        true
    }
}
