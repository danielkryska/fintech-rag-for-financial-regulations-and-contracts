output "assets_bucket_name" {
  description = "Web assets bucket name."
  value       = aws_s3_bucket.assets.id
}

output "assets_bucket_arn" {
  description = "Web assets bucket ARN."
  value       = aws_s3_bucket.assets.arn
}

output "assets_bucket_regional_domain_name" {
  description = "Regional domain name for the assets bucket."
  value       = aws_s3_bucket.assets.bucket_regional_domain_name
}
