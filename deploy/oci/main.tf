# Upload main.tf, bootstrap.sh, admin.pub and optionally admin.cidr at the ZIP root.
# Resource Manager supplies credentials and prepopulates the three OCI identifiers.
# Confirm remaining Always Free compute, network and storage allowances before applying.
terraform {
  required_version = ">= 1.5.0, < 2.0.0"

  required_providers {
    oci = {
      source  = "oracle/oci"
      version = "~> 7.0"
    }
  }
}

variable "tenancy_ocid" {
  type = string
}

variable "compartment_ocid" {
  type = string
}

variable "region" {
  type = string

  validation {
    condition     = var.region == "ap-hyderabad-1"
    error_message = "This stack is restricted to ap-hyderabad-1."
  }
}

provider "oci" {
  region = var.region
}

data "oci_identity_region_subscriptions" "tenancy" {
  tenancy_id = var.tenancy_ocid
}

data "oci_identity_availability_domain" "ad1" {
  compartment_id = var.tenancy_ocid
  ad_number      = 1
}

data "oci_core_images" "compatible" {
  compartment_id = var.compartment_ocid
  shape          = local.shape
  state          = "AVAILABLE"
  sort_by        = "TIMECREATED"
  sort_order     = "DESC"
}

locals {
  shape         = "VM.Standard.E2.1.Micro"
  image_pattern = "^Canonical-Ubuntu-24[.]04-Minimal-[0-9]{4}[.][0-9]{2}[.][0-9]{2}-[0-9]+$"
  ubuntu_images = [
    for image in data.oci_core_images.compatible.images : image.id
    if image.compartment_id != var.compartment_ocid && can(regex(local.image_pattern, image.display_name))
  ]

  admin_cidr = fileexists("${path.module}/admin.cidr") ? trimspace(file("${path.module}/admin.cidr")) : ""
  allow_ssh  = can(cidrnetmask(local.admin_cidr)) && endswith(local.admin_cidr, "/32")
  tcp_ingress = merge(
    { "80" = "0.0.0.0/0", "443" = "0.0.0.0/0" },
    local.allow_ssh ? { "22" = local.admin_cidr } : {}
  )

  # Cloud-init runs on first boot. Keep credentials and private keys out of the ZIP.
  metadata = {
    ssh_authorized_keys = fileexists("${path.module}/admin.pub") ? trimspace(file("${path.module}/admin.pub")) : ""
    user_data           = fileexists("${path.module}/bootstrap.sh") ? filebase64("${path.module}/bootstrap.sh") : ""
  }
}

resource "oci_core_vcn" "twiggy" {
  compartment_id = var.compartment_ocid
  display_name   = "twiggy-vcn"
  dns_label      = "twiggy"
  cidr_blocks    = ["10.86.0.0/16"]

  lifecycle {
    precondition {
      condition = anytrue([
        for region in data.oci_identity_region_subscriptions.tenancy.region_subscriptions :
        region.is_home_region && region.region_name == var.region
      ])
      error_message = "Always Free compute and boot volumes require Hyderabad to be the tenancy home region."
    }
    precondition {
      condition     = local.admin_cidr == "" || local.allow_ssh
      error_message = "Leave admin.cidr empty to disable SSH or supply one IPv4 address with a /32 prefix."
    }
  }
}

resource "oci_core_internet_gateway" "web" {
  compartment_id = var.compartment_ocid
  vcn_id         = oci_core_vcn.twiggy.id
  display_name   = "twiggy-internet"
  enabled        = true
}

resource "oci_core_route_table" "web" {
  compartment_id = var.compartment_ocid
  vcn_id         = oci_core_vcn.twiggy.id
  display_name   = "twiggy-public"

  route_rules {
    destination       = "0.0.0.0/0"
    destination_type  = "CIDR_BLOCK"
    network_entity_id = oci_core_internet_gateway.web.id
  }
}

resource "oci_core_security_list" "web" {
  compartment_id = var.compartment_ocid
  vcn_id         = oci_core_vcn.twiggy.id
  display_name   = "twiggy-web"

  dynamic "ingress_security_rules" {
    for_each = local.tcp_ingress
    iterator = rule
    content {
      protocol  = "6"
      source    = rule.value
      stateless = false
      tcp_options {
        min = tonumber(rule.key)
        max = tonumber(rule.key)
      }
    }
  }

  ingress_security_rules {
    description = "IPv4 Path MTU Discovery"
    protocol    = "1"
    source      = "0.0.0.0/0"
    stateless   = false
    icmp_options {
      type = 3
      code = 4
    }
  }

  egress_security_rules {
    destination = "0.0.0.0/0"
    protocol    = "all"
    stateless   = false
  }
}

resource "oci_core_subnet" "web" {
  compartment_id             = var.compartment_ocid
  availability_domain        = data.oci_identity_availability_domain.ad1.name
  vcn_id                     = oci_core_vcn.twiggy.id
  display_name               = "twiggy-public"
  dns_label                  = "web"
  cidr_block                 = "10.86.1.0/24"
  prohibit_public_ip_on_vnic = false
  route_table_id             = oci_core_route_table.web.id
  security_list_ids          = [oci_core_security_list.web.id]
}

resource "oci_core_instance" "app" {
  compartment_id      = var.compartment_ocid
  availability_domain = data.oci_identity_availability_domain.ad1.name
  display_name        = "twiggy-genie"
  shape               = local.shape
  metadata            = local.metadata

  instance_options {
    are_legacy_imds_endpoints_disabled = true
  }

  create_vnic_details {
    subnet_id        = oci_core_subnet.web.id
    assign_public_ip = true
    hostname_label   = "genie"
  }

  source_details {
    source_type             = "image"
    source_id               = try(local.ubuntu_images[0], null)
    boot_volume_size_in_gbs = 50
    boot_volume_vpus_per_gb = 10
  }

  lifecycle {
    # A routine platform image refresh must never replace the VM and its database.
    ignore_changes = [source_details[0].source_id]

    precondition {
      condition     = length(local.ubuntu_images) > 0
      error_message = "No compatible Ubuntu 24.04 Minimal platform image was found in Hyderabad."
    }
    precondition {
      condition     = local.metadata.ssh_authorized_keys != "" && !strcontains(local.metadata.ssh_authorized_keys, "PRIVATE KEY")
      error_message = "Include the public SSH key in admin.pub. Never upload the private key."
    }
    precondition {
      condition     = local.metadata.user_data != "" && length(jsonencode(local.metadata)) <= 32000
      error_message = "Include bootstrap.sh and keep total encoded OCI instance metadata within 32,000 bytes."
    }
  }
}

output "public_ip" {
  description = "Public IPv4 address of the Twiggy Genie VM. Cloud-init may still be running."
  value       = oci_core_instance.app.public_ip
}
