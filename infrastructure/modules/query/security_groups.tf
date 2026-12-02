# Target-state Lambda security groups. MiniStack runs Lambda in-process, so these
# are not attached locally; they encode the prod topology (ADR-0008, SECURITY.md):
# HTTPS to the interface endpoints and, for the file service, OpenSearch only.
resource "aws_security_group" "file_service" {
  name        = "${var.name_prefix}-file-service-${var.env}"
  description = "File service egress to VPC endpoints and OpenSearch (${var.env})"
  vpc_id      = var.vpc_id

  egress {
    description     = "HTTPS to VPC interface endpoints"
    from_port       = 443
    to_port         = 443
    protocol        = "tcp"
    security_groups = [var.endpoint_security_group_id]
  }

  dynamic "egress" {
    for_each = var.opensearch_security_group_id == "" ? [] : [var.opensearch_security_group_id]

    content {
      description     = "HTTPS to the OpenSearch domain"
      from_port       = 443
      to_port         = 443
      protocol        = "tcp"
      security_groups = [egress.value]
    }
  }

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-file-service-${var.env}"
  })
}

resource "aws_security_group" "authorizer" {
  name        = "${var.name_prefix}-authorizer-${var.env}"
  description = "Authorizer egress to VPC endpoints and the private IdP path (${var.env})"
  vpc_id      = var.vpc_id

  egress {
    description     = "HTTPS to VPC interface endpoints"
    from_port       = 443
    to_port         = 443
    protocol        = "tcp"
    security_groups = [var.endpoint_security_group_id]
  }

  # The private IdP egress path is an open decision recorded in the Level 3
  # drawing; no internet or NAT egress exists.

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-authorizer-${var.env}"
  })
}

# The endpoint security group accepts HTTPS only from the application groups.
resource "aws_security_group_rule" "endpoint_from_file_service" {
  type                     = "ingress"
  description              = "HTTPS from the file service"
  security_group_id        = var.endpoint_security_group_id
  source_security_group_id = aws_security_group.file_service.id
  from_port                = 443
  to_port                  = 443
  protocol                 = "tcp"
}

resource "aws_security_group_rule" "endpoint_from_authorizer" {
  type                     = "ingress"
  description              = "HTTPS from the authorizer"
  security_group_id        = var.endpoint_security_group_id
  source_security_group_id = aws_security_group.authorizer.id
  from_port                = 443
  to_port                  = 443
  protocol                 = "tcp"
}
