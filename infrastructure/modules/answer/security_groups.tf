resource "aws_security_group" "valkey" {
  name        = "${var.name_prefix}-valkey-${var.env}"
  description = "Valkey access from the answer worker and edge service (${var.env})"
  vpc_id      = var.vpc_id

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-valkey-${var.env}"
  })
}

resource "aws_security_group" "answer" {
  name        = "${var.name_prefix}-answer-${var.env}"
  description = "Answer worker egress to VPC endpoints and Valkey (${var.env})"
  vpc_id      = var.vpc_id

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-answer-${var.env}"
  })
}

resource "aws_security_group" "edge" {
  name        = "${var.name_prefix}-edge-${var.env}"
  description = "Edge streaming service ingress from the ALB, egress to endpoints and Valkey (${var.env})"
  vpc_id      = var.vpc_id

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-edge-${var.env}"
  })
}

resource "aws_security_group" "alb" {
  name        = "${var.name_prefix}-alb-edge-${var.env}"
  description = "Internal edge ALB ingress from the corporate VPN (${var.env})"
  vpc_id      = var.vpc_id

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-alb-edge-${var.env}"
  })
}

# Every rule is a separate resource. Inline rules mixed with these would make
# Terraform and the provider disagree about the group's rule set on every plan.
resource "aws_security_group_rule" "answer_to_endpoints" {
  type                     = "egress"
  description              = "HTTPS to VPC interface endpoints"
  security_group_id        = aws_security_group.answer.id
  source_security_group_id = var.endpoint_security_group_id
  from_port                = 443
  to_port                  = 443
  protocol                 = "tcp"
}

resource "aws_security_group_rule" "valkey_from_answer" {
  type                     = "ingress"
  description              = "Valkey from the answer worker"
  security_group_id        = aws_security_group.valkey.id
  source_security_group_id = aws_security_group.answer.id
  from_port                = 6379
  to_port                  = 6379
  protocol                 = "tcp"
}

resource "aws_security_group_rule" "answer_to_llm" {
  count = length(var.llm_egress_cidrs) > 0 ? 1 : 0

  type              = "egress"
  description       = "HTTPS to the approved LLM endpoint through the single egress path"
  security_group_id = aws_security_group.answer.id
  cidr_blocks       = var.llm_egress_cidrs
  from_port         = 443
  to_port           = 443
  protocol          = "tcp"
}

resource "aws_security_group_rule" "answer_to_valkey" {
  type                     = "egress"
  description              = "Valkey from the answer worker"
  security_group_id        = aws_security_group.answer.id
  source_security_group_id = aws_security_group.valkey.id
  from_port                = 6379
  to_port                  = 6379
  protocol                 = "tcp"
}

resource "aws_security_group_rule" "valkey_from_edge" {
  type                     = "ingress"
  description              = "Valkey from the edge service"
  security_group_id        = aws_security_group.valkey.id
  source_security_group_id = aws_security_group.edge.id
  from_port                = 6379
  to_port                  = 6379
  protocol                 = "tcp"
}

resource "aws_security_group_rule" "edge_to_endpoints" {
  type                     = "egress"
  description              = "HTTPS to VPC interface endpoints"
  security_group_id        = aws_security_group.edge.id
  source_security_group_id = var.endpoint_security_group_id
  from_port                = 443
  to_port                  = 443
  protocol                 = "tcp"
}

resource "aws_security_group_rule" "edge_to_valkey" {
  type                     = "egress"
  description              = "Valkey from the edge service"
  security_group_id        = aws_security_group.edge.id
  source_security_group_id = aws_security_group.valkey.id
  from_port                = 6379
  to_port                  = 6379
  protocol                 = "tcp"
}

resource "aws_security_group_rule" "edge_from_alb" {
  type                     = "ingress"
  description              = "HTTP from the edge ALB"
  security_group_id        = aws_security_group.edge.id
  source_security_group_id = aws_security_group.alb.id
  from_port                = 8080
  to_port                  = 8080
  protocol                 = "tcp"
}

resource "aws_security_group_rule" "alb_from_vpn" {
  type              = "ingress"
  description       = "HTTPS from the corporate VPN"
  security_group_id = aws_security_group.alb.id
  cidr_blocks       = [var.client_vpn_cidr]
  from_port         = 443
  to_port           = 443
  protocol          = "tcp"
}

resource "aws_security_group_rule" "alb_to_edge" {
  type                     = "egress"
  description              = "HTTP to the edge service"
  security_group_id        = aws_security_group.alb.id
  source_security_group_id = aws_security_group.edge.id
  from_port                = 8080
  to_port                  = 8080
  protocol                 = "tcp"
}

resource "aws_security_group_rule" "endpoint_from_answer" {
  type                     = "ingress"
  description              = "HTTPS from the answer worker"
  security_group_id        = var.endpoint_security_group_id
  source_security_group_id = aws_security_group.answer.id
  from_port                = 443
  to_port                  = 443
  protocol                 = "tcp"
}

resource "aws_security_group_rule" "endpoint_from_edge" {
  type                     = "ingress"
  description              = "HTTPS from the edge service"
  security_group_id        = var.endpoint_security_group_id
  source_security_group_id = aws_security_group.edge.id
  from_port                = 443
  to_port                  = 443
  protocol                 = "tcp"
}
