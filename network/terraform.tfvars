# The single v1 environment is local, backed by MiniStack.
env            = "local"
region         = "eu-central-1"
use_localstack = true

state_bucket_name = "rag-tfstate-local"
state_kms_alias   = "alias/rag-tfstate-local"

# One AZ locally; the emulator does not enforce routing or endpoint policies.
availability_zones    = ["eu-central-1a"]
app_subnet_cidrs      = ["10.40.0.0/20"]
data_subnet_cidrs     = ["10.40.64.0/22"]
endpoint_subnet_cidrs = ["10.40.80.0/24"]

enable_gateway_endpoints = true
# MiniStack creates endpoint resources but has no endpoint ids or private DNS to route through.
enable_interface_endpoints = false
enable_flow_logs           = false
