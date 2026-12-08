-- 016只读校验，预期两行PASS。
SELECT 'credential_ref_absent' AS check_name,
       IF(COUNT(*) = 0, 'PASS', 'FAIL') AS status
FROM information_schema.COLUMNS
WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'shop_login_config' AND COLUMN_NAME = 'credential_ref';

SELECT 'password_ciphertext_present' AS check_name,
       IF(COLUMN_NAME IS NOT NULL AND COLUMN_COMMENT <> '', 'PASS', 'FAIL') AS status
FROM information_schema.COLUMNS
WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'shop_login_config' AND COLUMN_NAME = 'password_ciphertext';
