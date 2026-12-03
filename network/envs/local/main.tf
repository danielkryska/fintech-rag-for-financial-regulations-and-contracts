locals {
  tags = merge(var.tags, {
    Environment = var.env
  })
}

module "state_bucket" {
  source    = "../../modules/state_bucket"
  providers = { aws = aws }

  env           = var.env
  bucket_name   = var.state_bucket_name
  kms_alias     = var.state_kms_alias
  force_destroy = var.env == "local"
  tags          = local.tags
}

module "vpc" {
  source    = "../../modules/vpc"
  providers = { aws = aws }

  env                                = var.env
  region                             = var.region
  vpc_cidr                           = var.vpc_cidr
  availability_zones                 = var.availability_zones
  app_subnet_cidrs                   = var.app_subnet_cidrs
  data_subnet_cidrs                  = var.data_subnet_cidrs
  endpoint_subnet_cidrs              = var.endpoint_subnet_cidrs
  enable_gateway_endpoints           = var.enable_gateway_endpoints
  enable_interface_endpoints         = var.enable_interface_endpoints
  interface_endpoint_services        = var.interface_endpoint_services
  endpoint_client_security_group_ids = var.endpoint_client_security_group_ids
  enable_flow_logs                   = var.enable_flow_logs
  flow_log_retention_days            = var.flow_log_retention_days
  tags                               = local.tags
}
