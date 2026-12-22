-- R64：把「alias 映射后命中率」落成一列。
-- R63 只把它塞在 detail_json 里，趋势图和列表想读就得解析 JSON 才能看到；
-- 这里补一列，历史行留 NULL，读的时候按 NULL 处理（别用 0 冒充）。
ALTER TABLE lora_evals ADD COLUMN alias_tool_acc REAL;
