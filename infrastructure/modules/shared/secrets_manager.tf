# Secret containers are created here; values are set out of band by the owning
# step and are never stored in Terraform state. Step 5 adds the OIDC secrets.
resource "aws_secretsmanager_secret" "this" {
  for_each = var.secrets

  name        = "${var.name_prefix}/${var.env}/${each.key}"
  description = each.value
  kms_key_id  = aws_kms_key.main.arn

  tags = merge(local.tags, {
    Name = "${var.name_prefix}/${var.env}/${each.key}"
  })
}
