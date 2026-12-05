locals {
  ner_endpoint_name = "${var.name_prefix}-ner-endpoint-${var.env}"
  ner_image_uri     = var.ner_model_image_uri != "" ? var.ner_model_image_uri : "${aws_ecr_repository.ner.repository_url}:latest"
}

resource "aws_cloudwatch_log_group" "sagemaker_ner" {
  count = var.emulator ? 0 : 1

  name              = "/aws/sagemaker/Endpoints/${local.ner_endpoint_name}"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn

  tags = merge(local.tags, {
    Name = "/aws/sagemaker/Endpoints/${local.ner_endpoint_name}"
  })
}

resource "aws_sagemaker_model" "ner" {
  count = var.emulator ? 0 : 1

  name                     = "${var.name_prefix}-ner-model-${var.env}"
  execution_role_arn       = aws_iam_role.sagemaker_ner[0].arn
  enable_network_isolation = true

  primary_container {
    image = local.ner_image_uri
  }

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-ner-model-${var.env}"
  })
}

resource "aws_sagemaker_endpoint_configuration" "ner" {
  count = var.emulator ? 0 : 1

  name = "${var.name_prefix}-ner-endpoint-config-${var.env}"

  production_variants {
    variant_name           = "AllTraffic"
    model_name             = aws_sagemaker_model.ner[0].name
    initial_instance_count = 1
    instance_type          = var.ner_instance_type
    initial_variant_weight = 1
  }

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-ner-endpoint-config-${var.env}"
  })
}

resource "aws_sagemaker_endpoint" "ner" {
  count = var.emulator ? 0 : 1

  name                 = local.ner_endpoint_name
  endpoint_config_name = aws_sagemaker_endpoint_configuration.ner[0].name

  tags = merge(local.tags, {
    Name = local.ner_endpoint_name
  })
}
