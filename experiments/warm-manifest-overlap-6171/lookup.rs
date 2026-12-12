    /// Resolve one stored name in memory without touching process-level manifest state.
    pub(in crate::pipeline) fn test_lookup(key: &str, before: &str, after: &str, pso: &str) -> bool {
        let identity = |value: &str| {
            let mut data = parts();
            data.env = blob_env([(OsString::from(key), OsString::from(value))].into_iter());
            data.identity()
        };
        let title = [1; 16];
        let bytes = encode(&identity(before), vec![(title, hex16(pso).unwrap())]);
        let entries = decode(&bytes, &identity(after));
        entries.and_then(|map| map.get(&title).map(to_hex)).as_deref() == Some(pso)
    }
