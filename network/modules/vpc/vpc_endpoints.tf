data "aws_caller_identity" "current" {}

locals {
  gateway_services = var.enable_gateway_endpoints ? toset(["s3", "dynamodb"]) : toset([])
  interface_services = (
    var.enable_interface_endpoints ? toset(var.interface_endpoint_services) : toset([])
  )
}

data "aws_iam_policy_document" "gateway" {
  for_each = local.gateway_services

  statement {
    sid    = "AllowRagResourcesOnly"
    effect = "Allow"

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    actions = (
      each.key == "s3"
      ? ["s3:*"]
      : ["dynamodb:*"]
    )

    resources = (
      each.key == "s3"
      ? [
        "arn:aws:s3:::rag-*",
        "arn:aws:s3:::rag-*/*",
      ]
      : [
        "arn:aws:dynamodb:*:*:table/rag-*",
        "arn:aws:dynamodb:*:*:table/rag-*/index/*",
      ]
    )

    condition {
      test     = "StringEquals"
      variable = "aws:PrincipalAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }
  }
}

resource "aws_vpc_endpoint" "gateway" {
  for_each = local.gateway_services

  vpc_id            = aws_vpc.main.id
  service_name      = "com.amazonaws.${var.region}.${each.key}"
  vpc_endpoint_type = "Gateway"

  route_table_ids = aws_route_table.main[*].id
  policy          = data.aws_iam_policy_document.gateway[each.key].json

  tags = merge(var.tags, {
    Name        = "rag-${each.key}-endpoint-${var.env}"
    Environment = var.env
  })
}

data "aws_iam_policy_document" "interface" {
  for_each = local.interface_services

  statement {
    sid    = "AllowAccountOnly"
    effect = "Allow"

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    actions   = ["*"]
    resources = ["*"]

    condition {
      test     = "StringEquals"
      variable = "aws:PrincipalAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }
  }
}

resource "aws_vpc_endpoint" "interface" {
  for_each = local.interface_services

  vpc_id              = aws_vpc.main.id
  service_name        = "com.amazonaws.${var.region}.${each.key}"
  vpc_endpoint_type   = "Interface"
  subnet_ids          = aws_subnet.endpoints[*].id
  security_group_ids  = [aws_security_group.endpoints.id]
  private_dns_enabled = true
  policy              = data.aws_iam_policy_document.interface[each.key].json

  tags = merge(var.tags, {
    Name        = "rag-${each.key}-endpoint-${var.env}"
    Environment = var.env
  })
}
