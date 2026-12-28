-- R202：证据包 PDF 正本 + 公证回执回填
-- 为什么把 PDF 列放在 compliance_packs 上：正本是包的派生物，一包一正本，没有版本史。
ALTER TABLE compliance_packs ADD COLUMN pdf_path TEXT;
ALTER TABLE compliance_packs ADD COLUMN pdf_sha256 TEXT;
ALTER TABLE compliance_packs ADD COLUMN pdf_pages INTEGER;
ALTER TABLE compliance_packs ADD COLUMN notary_provider TEXT;
ALTER TABLE compliance_packs ADD COLUMN notary_receipt_path TEXT;
