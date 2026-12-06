resource "aws_ecr_repository" "pii_worker" {
  name                 = "${var.name_prefix}-pii-worker-${var.env}"
  image_tag_mutability = "MUTABLE"

  image_scanning_configuration {
    scan_on_push = true
  }

  encryption_configuration {
    encryption_type = "KMS"
    kms_key         = var.kms_key_arn
  }

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-pii-worker-${var.env}"
  })
}

resource "aws_ecr_lifecycle_policy" "pii_worker" {
  repository = aws_ecr_repository.pii_worker.name

  policy = jsonencode({
    rules = [
      {
        rulePriority = 1
        description  = "Expire untagged images after 14 days"
        selection = {
          tagStatus   = "untagged"
          countType   = "sinceImagePushed"
          countUnit   = "days"
          countNumber = 14
        }
        action = { type = "expire" }
      },
    ]
  })
}

resource "aws_ecr_repository" "ner" {
  name                 = "${var.name_prefix}-ner-${var.env}"
  image_tag_mutability = "MUTABLE"

  image_scanning_configuration {
    scan_on_push = true
  }

  encryption_configuration {
    encryption_type = "KMS"
    kms_key         = var.kms_key_arn
  }

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-ner-${var.env}"
  })
}

resource "aws_ecr_lifecycle_policy" "ner" {
  repository = aws_ecr_repository.ner.name

  policy = jsonencode({
    rules = [
      {
        rulePriority = 1
        description  = "Expire untagged images after 14 days"
        selection = {
          tagStatus   = "untagged"
          countType   = "sinceImagePushed"
          countUnit   = "days"
          countNumber = 14
        }
        action = { type = "expire" }
      },
    ]
  })
}
