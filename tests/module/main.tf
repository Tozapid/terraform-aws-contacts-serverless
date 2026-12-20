# The module of this repository with the least it takes, for terraform
# validate in the CI: nothing deploys it. The public demo (demo/) is static
# files and does not call the module.
terraform {
  required_version = ">= 1.10.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0, != 6.69.0"
    }
  }
}

provider "aws" {
  region = "eu-central-1"
}

provider "aws" {
  alias  = "global"
  region = "us-east-1"
}

module "contacts" {
  source = "../../"

  providers = {
    aws        = aws
    aws.global = aws.global
  }

  name        = "contacts-validate"
  admin_email = "you@example.com"
}
