data "terraform_remote_state" "network" {
  backend = "s3"

  config = {
    bucket = var.state_bucket
    key    = "network/local.tfstate"
    region = var.region
    # MiniStack emulator placeholders; not credentials.
    access_key = "test"
    secret_key = "test"
    endpoints = {
      s3 = var.localstack_endpoint
    }
    use_path_style              = "true"
    skip_credentials_validation = "true"
    skip_region_validation      = "true"
    skip_metadata_api_check     = "true"
    skip_requesting_account_id  = "true"
  }
}
