ALTER TABLE otp_channel
  ADD COLUMN device_id VARCHAR(64) NULL AFTER id,
  ADD KEY ix_otp_channel_device (device_id),
  ADD CONSTRAINT fk_otp_channel_device FOREIGN KEY (device_id) REFERENCES otp_device(id);
