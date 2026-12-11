locals {
  edge_env = {
    LOG_LEVEL                      = "INFO"
    ENV                            = var.env
    APP_ENV                        = var.env
    AWS_REGION                     = data.aws_region.current.region
    AWS_DEFAULT_REGION             = data.aws_region.current.region
    OTEL_EXPORTER_OTLP_ENDPOINT    = var.otel_endpoint
    OTEL_EXPORTER_OTLP_PROTOCOL    = "grpc"
    OTEL_EXPORTER_OTLP_INSECURE    = "true"
    OTEL_TRACES_ENABLED            = "true"
    OTEL_METRICS_ENABLED           = "true"
    OTEL_SERVICE_NAME              = "rag-edge"
    EDGE_AUDIENCE                  = var.edge_audience
    EDGE_IDLE_TIMEOUT_SECONDS      = tostring(var.edge_idle_timeout_seconds)
    EDGE_KEEPALIVE_SECONDS         = tostring(var.edge_keepalive_seconds)
    STREAM_READ_BLOCK_MS           = tostring(var.stream_read_block_ms)
    VALKEY_URL                     = local.resolved_valkey_url
    QUESTIONS_TABLE                = var.questions_table
    QUOTA_TABLE                    = var.quota_table
    AUDIT_BUCKET                   = var.audit_bucket
    QUOTA_USER_CAPACITY            = tostring(var.quota_user_capacity)
    QUOTA_USER_REFILL_PER_SECOND   = tostring(var.quota_user_refill_per_second)
    QUOTA_TENANT_CAPACITY          = tostring(var.quota_tenant_capacity)
    QUOTA_TENANT_REFILL_PER_SECOND = tostring(var.quota_tenant_refill_per_second)
    OIDC_ISSUER                    = var.oidc_issuer
    OIDC_JWKS_URL                  = var.oidc_jwks_url
    OIDC_AZP_ALLOWLIST             = var.oidc_azp_allowlist
    OIDC_JWKS_CACHE_SECONDS        = tostring(var.oidc_jwks_cache_seconds)
  }
}

resource "aws_ecs_task_definition" "edge" {
  count = var.emulator ? 0 : 1

  family                   = local.edge_name
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = "512"
  memory                   = "1024"
  execution_role_arn       = aws_iam_role.edge_execution[0].arn
  task_role_arn            = aws_iam_role.edge_task[0].arn

  container_definitions = jsonencode([
    {
      name      = "edge"
      image     = "${aws_ecr_repository.edge.repository_url}:${var.edge_image_tag}"
      essential = true
      portMappings = [
        {
          containerPort = local.edge_container_port
          protocol      = "tcp"
        },
      ]
      environment = [
        for key, value in local.edge_env : {
          name  = key
          value = tostring(value)
        }
      ]
      healthCheck = {
        command     = ["CMD", "python", "-c", "import socket; socket.create_connection(('127.0.0.1', 8080), 2)"]
        interval    = 30
        timeout     = 5
        retries     = 3
        startPeriod = 20
      }
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          awslogs-group         = aws_cloudwatch_log_group.edge.name
          awslogs-region        = var.aws_region
          awslogs-stream-prefix = "edge"
        }
      }
    },
  ])

  tags = merge(local.tags, {
    Name = local.edge_name
  })
}

resource "aws_ecs_service" "edge" {
  count = var.emulator ? 0 : 1

  name            = local.edge_name
  cluster         = var.ecs_cluster_arn
  task_definition = aws_ecs_task_definition.edge[0].arn
  desired_count   = 1
  launch_type     = "FARGATE"

  network_configuration {
    subnets          = var.ecs_subnet_ids
    security_groups  = [aws_security_group.edge.id]
    assign_public_ip = false
  }

  load_balancer {
    target_group_arn = aws_lb_target_group.edge[0].arn
    container_name   = "edge"
    container_port   = local.edge_container_port
  }

  depends_on = [
    aws_iam_role_policy_attachment.edge_execution[0],
    aws_iam_role_policy_attachment.edge_task[0],
  ]

  tags = merge(local.tags, {
    Name = local.edge_name
  })
}
