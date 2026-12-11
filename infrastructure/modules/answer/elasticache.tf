resource "aws_elasticache_serverless_cache" "valkey" {
  count = var.emulator ? 0 : 1

  name                 = "${var.name_prefix}-valkey-${var.env}"
  engine               = "valkey"
  major_engine_version = "8.0"
  description          = "Answer stream and cancel store (${var.env})"
  security_group_ids   = [aws_security_group.valkey.id]
  subnet_ids           = var.data_subnet_ids
  kms_key_id           = var.kms_key_arn

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-valkey-${var.env}"
  })
}
