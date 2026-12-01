/** Local routing contract. Remote origins are reserved for the federation profile. */
export type InstanceReference = {
  instance_id: string
  environment_id?: string
  cluster_id?: string
  service_namespace?: string
  trust_domain?: string
  deployment_region?: string
  remote_capability_reference?: string
}
