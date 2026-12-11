output "vpc_id" {
  description = "VPC id."
  value       = aws_vpc.main.id
}

output "vpc_cidr" {
  description = "VPC CIDR block."
  value       = aws_vpc.main.cidr_block
}

output "availability_zones" {
  description = "Availability zones used."
  value       = var.availability_zones
}

output "app_subnet_ids" {
  description = "Application subnet ids."
  value       = aws_subnet.app[*].id
}

output "data_subnet_ids" {
  description = "Data subnet ids."
  value       = aws_subnet.data[*].id
}

output "endpoint_subnet_ids" {
  description = "Endpoint subnet ids."
  value       = aws_subnet.endpoints[*].id
}

output "private_subnet_ids" {
  description = "Application and data subnet ids."
  value       = concat(aws_subnet.app[*].id, aws_subnet.data[*].id)
}

output "llm_egress_subnet_ids" {
  description = "Private LLM egress subnet ids; empty except in prod."
  value       = aws_subnet.llm_egress_private[*].id
}

output "route_table_ids" {
  description = "Route table ids, one per AZ."
  value       = aws_route_table.main[*].id
}

output "endpoint_security_group_id" {
  description = "Security group for interface endpoints."
  value       = aws_security_group.endpoints.id
}

output "s3_endpoint_id" {
  description = "S3 gateway endpoint id, or null when disabled."
  value       = try(aws_vpc_endpoint.gateway["s3"].id, null)
}

output "dynamodb_endpoint_id" {
  description = "DynamoDB gateway endpoint id, or null when disabled."
  value       = try(aws_vpc_endpoint.gateway["dynamodb"].id, null)
}

output "execute_api_endpoint_id" {
  description = "execute-api interface endpoint id, or null when disabled."
  value       = try(aws_vpc_endpoint.interface["execute-api"].id, null)
}
