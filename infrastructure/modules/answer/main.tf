locals {
  tags = merge(var.tags, {
    Environment = var.env
  })

  answer_function_name = "${var.name_prefix}-answer-${var.env}"
  edge_name            = "${var.name_prefix}-edge-${var.env}"
  edge_container_port  = 8080

  answer_subnet_ids = length(var.llm_egress_subnet_ids) > 0 ? var.llm_egress_subnet_ids : var.lambda_subnet_ids

  valkey_host = var.emulator ? "" : try(aws_elasticache_serverless_cache.valkey[0].endpoint[0].address, "")
  # Serverless Valkey is TLS-only in prod; the local compose container is plain Redis.
  resolved_valkey_url = var.emulator ? var.valkey_url : (
    var.valkey_password == ""
    ? "rediss://${local.valkey_host}:6379/0"
    : "rediss://:${urlencode(var.valkey_password)}@${local.valkey_host}:6379/0"
  )
}

data "aws_region" "current" {}
