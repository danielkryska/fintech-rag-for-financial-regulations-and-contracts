resource "aws_cloudwatch_log_group" "pii_ecs" {
  name              = "/aws/ecs/${var.name_prefix}-pii-worker-${var.env}"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn

  tags = merge(local.tags, {
    Name = "/aws/ecs/${var.name_prefix}-pii-worker-${var.env}"
  })
}

resource "aws_ecs_task_definition" "pii_worker" {
  family                   = "${var.name_prefix}-pii-worker-${var.env}"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = "512"
  memory                   = "1024"
  execution_role_arn       = aws_iam_role.pii_execution.arn
  task_role_arn            = aws_iam_role.pii_task.arn

  container_definitions = jsonencode([
    {
      name      = "pii-worker"
      image     = "${aws_ecr_repository.pii_worker.repository_url}:${var.pii_worker_image_tag}"
      essential = true
      environment = [
        for key, value in local.pii_worker_environment : {
          name  = key
          value = tostring(value)
        }
      ]
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          awslogs-group         = aws_cloudwatch_log_group.pii_ecs.name
          awslogs-region        = var.aws_region
          awslogs-stream-prefix = "pii-worker"
        }
      }
    },
  ])

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-pii-worker-${var.env}"
  })
}

resource "aws_ecs_service" "pii_worker" {
  name            = "${var.name_prefix}-pii-worker-${var.env}"
  cluster         = var.ecs_cluster_arn
  task_definition = aws_ecs_task_definition.pii_worker.arn
  desired_count   = 1
  launch_type     = "FARGATE"

  network_configuration {
    subnets          = var.ecs_subnet_ids
    security_groups  = [aws_security_group.pii_worker.id]
    assign_public_ip = false
  }

  depends_on = [
    aws_iam_role_policy_attachment.pii_execution,
    aws_iam_role_policy_attachment.pii_task,
  ]

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-pii-worker-${var.env}"
  })
}
