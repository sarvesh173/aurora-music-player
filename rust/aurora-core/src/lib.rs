//! Aurora Rust core prototype: incremental migration, Python app stays shipping.
//! Phase 1 targets: library index (walkdir+rusqlite FTS5), audio sidecar
//! (cpal/symphonia for audible EQ/crossfade), MCP via rmcp. See docs/RUST_MIGRATION.md.
#[derive(Debug, Clone, PartialEq)]
pub struct Track { pub path: String, pub title: String, pub artist: String }
pub fn search<'a>(tracks: &'a [Track], query: &str) -> Vec<&'a Track> {
    let q = query.to_lowercase();
    tracks.iter().filter(|t| q.split_whitespace().all(|w|
        t.title.to_lowercase().contains(w) || t.artist.to_lowercase().contains(w))).collect()
}
#[cfg(test)]
mod tests { use super::*;
    #[test] fn substring_search() {
        let ts = vec![Track{path:"a.mp3".into(),title:"Tum Hi Ho".into(),artist:"Arijit".into()}];
        assert_eq!(search(&ts,"tum-hi").len(),0); // parity note: FTS5 trigram in real index
        assert_eq!(search(&ts,"tum hi").len(),1);
    }
}
