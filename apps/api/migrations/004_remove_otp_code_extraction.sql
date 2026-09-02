-- OTP messages retain the complete SMS body. Code extraction is performed by
-- rpa-sdk, so these legacy configuration/storage columns are optional.
ALTER TABLE otp_channel
  MODIFY COLUMN code_regex VARCHAR(512) NULL;

ALTER TABLE otp_message
  MODIFY COLUMN code VARCHAR(32) NULL;
