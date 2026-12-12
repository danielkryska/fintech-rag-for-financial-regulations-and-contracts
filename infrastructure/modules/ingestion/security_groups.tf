# The ingestion workers egress only to the VPC interface endpoints; their subnets
# use route tables with no default route, so the production LLM-egress path is
# unreachable from them. MiniStack runs Lambda in-process, so the group is
# attached only in the prod VPC configuration.
resource "aws_security_group" "worker" {
  name        = "${var.name_prefix}-ingestion-worker-${var.env}"
  description = "Ingestion workers egress to VPC endpoints (${var.env})"
  vpc_id      = var.vpc_id

  egress {
    description     = "HTTPS to VPC interface endpoints"
    from_port       = 443
    to_port         = 443
    protocol        = "tcp"
    security_groups = [var.endpoint_security_group_id]
  }

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-ingestion-worker-${var.env}"
  })
}

resource "aws_security_group_rule" "endpoint_from_worker" {
  type                     = "ingress"
  description              = "HTTPS from the ingestion workers"
  security_group_id        = var.endpoint_security_group_id
  source_security_group_id = aws_security_group.worker.id
  from_port                = 443
  to_port                  = 443
  protocol                 = "tcp"
}

resource "aws_security_group" "pii_worker" {
  count = var.emulator ? 0 : 1

  name        = "${var.name_prefix}-ecs-pii-worker-${var.env}"
  description = "PII redaction task egress to VPC endpoints (${var.env})"
  vpc_id      = var.vpc_id

  egress {
    description     = "HTTPS to VPC interface endpoints"
    from_port       = 443
    to_port         = 443
    protocol        = "tcp"
    security_groups = [var.endpoint_security_group_id]
  }

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-ecs-pii-worker-${var.env}"
  })
}

resource "aws_security_group_rule" "endpoint_from_pii_worker" {
  count = var.emulator ? 0 : 1

  type                     = "ingress"
  description              = "HTTPS from the PII redaction task"
  security_group_id        = var.endpoint_security_group_id
  source_security_group_id = aws_security_group.pii_worker[0].id
  from_port                = 443
  to_port                  = 443
  protocol                 = "tcp"
}
