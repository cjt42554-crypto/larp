impl Prefix {
    fn from_slice(&mut self, sums: &[Summary], rest: &[Summary]) {
        let reads = rest.iter().any(|s| !s.title_writes.is_empty());
        if let [single] = sums {
            self.merge(single.writes.iter().copied(), single.reads.iter().copied(), reads);
        } else {
            self.merge(
                sums.iter().flat_map(|s| s.writes.iter().copied()),
                sums.iter().flat_map(|s| s.reads.iter().copied()),
                reads,
            );
        }
        for &copy in sums.iter().flat_map(|s| &s.non_carded_refreshes) {
            if !self.non_carded_refreshes.contains(&copy) {
                self.non_carded_refreshes.push(copy);
            }
        }
    }

    fn merge(
        &mut self,
        writes: impl Iterator<Item = (usize, usize, usize)> + Clone,
        reads: impl Iterator<Item = (usize, usize, usize, u8)>,
        need_reads: bool,
    ) {
        super::join_ranges(&mut self.written, writes.clone().map(|(_, a, b)| (a, b)));
        super::join_copy_ranges(&mut self.by_copy, writes);
        if need_reads {
            super::join_ranges(&mut self.read, reads.map(|(_, a, b, _)| (a, b)));
        }
    }
}
