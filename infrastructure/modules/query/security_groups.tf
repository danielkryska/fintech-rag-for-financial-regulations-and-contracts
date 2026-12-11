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

resource "aws_security_group" "bff" {
  name        = "${var.name_prefix}-bff-${var.env}"
  description = "Query BFF egress to VPC endpoints (${var.env})"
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
    Name = "${var.name_prefix}-bff-${var.env}"
  })
}

resource "aws_security_group" "pii_hydration" {
  name        = "${var.name_prefix}-pii-hydration-${var.env}"
  description = "PII hydration worker egress to VPC endpoints (${var.env})"
  vpc_id      = var.vpc_id

  egress {
    description     = "HTTPS to VPC interface endpoints"
    from_port       = 443
    to_port         = 443
    protocol        = "tcp"
    security_groups = [var.endpoint_security_group_id]
  }

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-pii-hydration-${var.env}"
  })
}

resource "aws_security_group" "query_prep" {
  name        = "${var.name_prefix}-query-prep-${var.env}"
  description = "Query preparation worker egress to VPC endpoints (${var.env})"
  vpc_id      = var.vpc_id

  egress {
    description     = "HTTPS to VPC interface endpoints"
    from_port       = 443
    to_port         = 443
    protocol        = "tcp"
    security_groups = [var.endpoint_security_group_id]
  }

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-query-prep-${var.env}"
  })
}

resource "aws_security_group" "retrieve" {
  name        = "${var.name_prefix}-retrieve-${var.env}"
  description = "Retrieval worker egress to VPC endpoints and OpenSearch (${var.env})"
  vpc_id      = var.vpc_id

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-retrieve-${var.env}"
  })
}

# The OpenSearch egress is added by the indexing module, which owns the domain
# security group; every rule on this group is a separate resource.
resource "aws_security_group_rule" "retrieve_to_endpoints" {
  type                     = "egress"
  description              = "HTTPS to VPC interface endpoints"
  security_group_id        = aws_security_group.retrieve.id
  source_security_group_id = var.endpoint_security_group_id
  from_port                = 443
  to_port                  = 443
  protocol                 = "tcp"
}

resource "aws_security_group_rule" "retrieve_to_llm" {
  count = length(var.llm_egress_cidrs) > 0 ? 1 : 0

  type              = "egress"
  description       = "HTTPS to the approved LLM endpoint through the single egress path"
  security_group_id = aws_security_group.retrieve.id
  cidr_blocks       = var.llm_egress_cidrs
  from_port         = 443
  to_port           = 443
  protocol          = "tcp"
}

resource "aws_security_group" "context_builder" {
  name        = "${var.name_prefix}-context-builder-${var.env}"
  description = "Context builder egress to VPC endpoints (${var.env})"
  vpc_id      = var.vpc_id

  egress {
    description     = "HTTPS to VPC interface endpoints"
    from_port       = 443
    to_port         = 443
    protocol        = "tcp"
    security_groups = [var.endpoint_security_group_id]
  }

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-context-builder-${var.env}"
  })
}

resource "aws_security_group_rule" "endpoint_from_bff" {
  type                     = "ingress"
  description              = "HTTPS from the query BFF"
  security_group_id        = var.endpoint_security_group_id
  source_security_group_id = aws_security_group.bff.id
  from_port                = 443
  to_port                  = 443
  protocol                 = "tcp"
}

resource "aws_security_group_rule" "endpoint_from_pii_hydration" {
  type                     = "ingress"
  description              = "HTTPS from the PII hydration worker"
  security_group_id        = var.endpoint_security_group_id
  source_security_group_id = aws_security_group.pii_hydration.id
  from_port                = 443
  to_port                  = 443
  protocol                 = "tcp"
}

resource "aws_security_group_rule" "endpoint_from_query_prep" {
  type                     = "ingress"
  description              = "HTTPS from the query preparation worker"
  security_group_id        = var.endpoint_security_group_id
  source_security_group_id = aws_security_group.query_prep.id
  from_port                = 443
  to_port                  = 443
  protocol                 = "tcp"
}

resource "aws_security_group_rule" "endpoint_from_retrieve" {
  type                     = "ingress"
  description              = "HTTPS from the retrieval worker"
  security_group_id        = var.endpoint_security_group_id
  source_security_group_id = aws_security_group.retrieve.id
  from_port                = 443
  to_port                  = 443
  protocol                 = "tcp"
}

resource "aws_security_group_rule" "endpoint_from_context_builder" {
  type                     = "ingress"
  description              = "HTTPS from the context builder"
  security_group_id        = var.endpoint_security_group_id
  source_security_group_id = aws_security_group.context_builder.id
  from_port                = 443
  to_port                  = 443
  protocol                 = "tcp"
}
