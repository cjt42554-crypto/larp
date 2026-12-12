impl Prefix {
    fn inline_ranges(&mut self, sums: &[Summary], rest: &[Summary]) {
        fn merge(ranges: &mut Vec<(usize, usize)>) {
            ranges.sort_unstable();
            ranges.dedup_by(|next, last| {
                if next.0 > last.1 {
                    return false;
                }
                last.1 = last.1.max(next.1);
                true
            });
        }
        let need_reads = rest.iter().any(|s| !s.title_writes.is_empty());
        for s in sums {
            for &(owner, a, b) in &s.writes {
                if a < b {
                    self.by_copy.push((owner, a, b));
                    self.written.push((a, b));
                }
            }
            if need_reads {
                self.read.extend(s.reads.iter().filter_map(|&(_, a, b, _)| (a < b).then_some((a, b))));
            }
            for &copy in &s.non_carded_refreshes {
                if !self.non_carded_refreshes.contains(&copy) {
                    self.non_carded_refreshes.push(copy);
                }
            }
        }
        if need_reads {
            merge(&mut self.read);
        }
        merge(&mut self.written);
        self.by_copy.sort_unstable();
        self.by_copy.dedup_by(|next, last| {
            if next.0 != last.0 || next.1 > last.2 {
                return false;
            }
            last.2 = last.2.max(next.2);
            true
        });
    }
}
