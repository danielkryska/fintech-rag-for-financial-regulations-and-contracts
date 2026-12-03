terraform {
  required_version = ">= 1.10.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }

    # Lambda packaging: the provider zips the handler folder and the staged
    # dependency directory, so no bespoke archive script runs at deploy time.
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.4"
    }
  }
}
