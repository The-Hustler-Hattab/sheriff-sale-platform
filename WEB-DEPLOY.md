# Sheriff UI on Vultr

Extract at the repository root. This adds a separate web workflow and template. It uses apps/web/Dockerfile, the existing production GitHub environment, three existing Actions secrets and the vultr-regcred pull secret in sheriff-sale. Verify the registry permits the new sheriff-public-web image. No database password is passed to the web container. The workflow needs create on pods/portforward for its loopback checks as well as deployment and service access. Protect the production environment and replace cluster-admin credentials with namespace-limited credentials.

## Launch
From the VM, check available memory and the existing service before deploying.

    free -h
    kubectl top nodes
    kubectl -n sheriff-sale get svc sheriff-public-api
    kubectl -n sheriff-sale get secret vultr-regcred

For private testing the canonical origin defaults to http://localhost:3000. For a real site set the GitHub Actions variable SHERIFF_SITE_ORIGIN to the HTTPS origin without a trailing slash and rerun on main. This does not create DNS, ingress or certificates.

Commit the two YAML files to main after review. GitHub builds on an amd64 runner, tests the saved page under the memory cap, pushes by SHA tag and deploys by digest. Do not kubectl apply the unrendered template. A failed post-deployment test does not undo the deployment.

## Private access
On the VM run and leave open

    kubectl -n sheriff-sale port-forward svc/sheriff-public-web 3000:3000

On Windows in another terminal use your normal SSH login

    ssh -N -L 3000:127.0.0.1:3000 root@144.202.30.99

Visit http://localhost:3000/sheriff-sales and try search, map, property details and a large XLSX export. Check VM usage repeatedly at idle and during these operations.

    kubectl -n sheriff-sale top pod -l app=sheriff-public-web --containers
    kubectl -n sheriff-sale get pods -l app=sheriff-public-web
    kubectl -n sheriff-sale describe pods -l app=sheriff-public-web

If metrics are unavailable check metrics-server. The 128Mi request is a scheduling input. The 256Mi limit is an initial trial. If memory repeatedly exceeds 200Mi, OOMKilled appears, or Node reports heap errors, inspect logs and increase the manifest limit to 384Mi if capacity permits. Match the docker run memory and memory-swap limits to 384m. Commit and retest. One Recreate replica saves rollout capacity at the expense of temporary downtime. Roll back to an existing good revision if needed, then revert in Git.

    kubectl -n sheriff-sale rollout undo deploy/sheriff-public-web
    kubectl -n sheriff-sale rollout status deploy/sheriff-public-web

## Optional public HTTPS

Use only after confirming your ingress class and Ready production ClusterIssuer. Replace all three placeholders in this example and save separately as web-ingress.yaml. Point DNS to your ingress and ensure its ACME challenge is reachable. If your installation uses a namespaced Issuer, provision one in sheriff-sale and use cert-manager.io/issuer instead. Configure HTTPS redirection using your ingress controller. Review public API proxy routes and request limits before exposure.

```yaml
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: sheriff-public-web
  namespace: sheriff-sale
  annotations:
    cert-manager.io/cluster-issuer: REPLACE_ISSUER
spec:
  ingressClassName: REPLACE_CLASS
  tls:
    - hosts: [REPLACE_HOST]
      secretName: sheriff-public-web-tls
  rules:
    - host: REPLACE_HOST
      http:
        paths:
          - path: /
            pathType: Prefix
            backend:
              service:
                name: sheriff-public-web
                port: {number: 3000}
```

    kubectl apply -f web-ingress.yaml
    kubectl -n sheriff-sale get ingress,certificate
