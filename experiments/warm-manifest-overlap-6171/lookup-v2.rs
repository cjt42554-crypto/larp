    /// Reopen one v2 entry and require both the header and the per-entry scope to match.
    pub(in crate::pipeline) fn test_lookup(key: &str, before: &str, after: &str, pso: &str) -> bool {
        let identity = |value: &str| {
            let mut data = parts();
            data.env = blob_env([(OsString::from(key), OsString::from(value))].into_iter());
            data.identity()
        };
        let title = [1; 16];
        let scope = [9; SCOPE];
        let bytes = encode(&identity(before), vec![(title, scope, hex16(pso).unwrap())]);
        let check = |entries: &Entries| {
            let key = to_hex(&title);
            assert_eq!(expected_in(entries, &key, [8; SCOPE]), None);
            expected_in(entries, &key, scope).as_deref() == Some(pso)
        };
        assert!(check(&decode(&bytes, &identity(before)).unwrap()));
        decode(&bytes, &identity(after)).as_ref().is_some_and(check)
    }
