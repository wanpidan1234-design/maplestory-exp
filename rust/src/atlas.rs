use serde::Deserialize;
use std::collections::{BTreeMap, VecDeque};

#[derive(Deserialize)]
struct Map {
    id: u32,
}
#[derive(Deserialize)]
struct Maps {
    maps: Vec<Map>,
}
#[derive(Deserialize)]
struct Arc {
    from: u32,
    to: u32,
}
#[derive(Deserialize)]
struct Navigation {
    arcs: Vec<Arc>,
}

pub struct Atlas(BTreeMap<u32, Vec<u32>>);

impl Atlas {
    pub fn from_json(maps: &[u8], navigation: &[u8]) -> serde_json::Result<Self> {
        let maps: Maps = serde_json::from_slice(maps)?;
        let nav: Navigation = serde_json::from_slice(navigation)?;
        let mut edges: BTreeMap<_, Vec<_>> =
            maps.maps.into_iter().map(|m| (m.id, Vec::new())).collect();
        for arc in nav.arcs {
            if arc.from != arc.to
                && edges.contains_key(&arc.to)
                && let Some(list) = edges.get_mut(&arc.from)
            {
                list.push(arc.to);
            }
        }
        for list in edges.values_mut() {
            list.sort_unstable();
            list.dedup();
        }
        Ok(Self(edges))
    }

    pub fn route(&self, start: u32, end: u32) -> Option<Vec<u32>> {
        if !self.0.contains_key(&start) || !self.0.contains_key(&end) {
            return None;
        }
        let mut visited = BTreeMap::from([(start, None)]);
        let mut queue = VecDeque::from([start]);
        while let Some(id) = queue.pop_front() {
            if id == end {
                let mut path = vec![end];
                let mut cursor = end;
                while let Some(parent) = visited[&cursor] {
                    path.push(parent);
                    cursor = parent;
                }
                path.reverse();
                return Some(path);
            }
            for &to in &self.0[&id] {
                if let std::collections::btree_map::Entry::Vacant(entry) = visited.entry(to) {
                    entry.insert(Some(id));
                    queue.push_back(to);
                }
            }
        }
        None
    }
}
