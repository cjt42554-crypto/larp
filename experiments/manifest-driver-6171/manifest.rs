    // Use actual environment filtering and translation settings. The remaining
    // header components stay at the deterministic values from parts().
    pub(in crate::pipeline) fn process_index(
        record: Option<&[u8]>, stage: u8, pso: &str, scope: &[u8],
    ) -> (String, String, Vec<u8>, Option<String>) {
        let mut fixed = parts();
        fixed.dir = scope.to_vec();
        fixed.env = blob_env(std::env::vars_os());
        fixed.translation = translation_settings();
        let id = fixed.identity();
        let title = [stage; 16];
        let expected = record.and_then(|file| decode(file, &id))
            .and_then(|table| table.get(&title).map(to_hex));
        let bytes = encode(&id, vec![(title, hex16(pso).unwrap())]);
        let hex = |a: &[u8]| a.iter().map(|n| format!("{n:02x}")).collect::<String>();
        (hex(&id), hex(&fixed.translation), bytes, expected)
    }
