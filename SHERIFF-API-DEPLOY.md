# Deploy the sheriff API

Extract into the repository root, including the hidden .github directory. Keep the existing Dockerfile. Do not apply the template by hand. The workflow fills the image placeholder.

## Before pushing to main

1. On the VM check the context, namespace and secret keys. Confirm the cluster is the intended target.
   
       kubectl config current-context
       kubectl get namespace sheriff-sale
       kubectl -n sheriff-sale describe secret vultr-regcred
       kubectl -n sheriff-sale describe secret sheriff-public-reader
       kubectl -n database get svc postgres-prod-rw

   The pull secret needs .dockerconfigjson and permission to pull the new image. The reader Secret needs key url containing a SQLAlchemy postgresql+psycopg2 URI for sheriff_web and llc. Verify the service name and port before using postgres-prod-rw.database.svc.cluster.local:5432. Keep credentials out of Git. Confirm the login can read the required public views. No database provisioning runs here.

2. In this repository's GitHub Actions secrets set VULTR_REGISTRY_USERNAME and VULTR_REGISTRY_PASSWORD with push access to ewr.vultrcr.com/hattab484964/sheriff-public-api. Set KUBE_CONFIG_B64 in the production environment or as a repo secret. Use a self-contained kubeconfig with a verified CA and endpoint reachable by GitHub runners. Restrict deployment credentials to sheriff-sale. Keep the database password in Kubernetes. Do not reuse a cluster administrator kubeconfig. Restrict production deployments to main. The workflow uses the kubectl on ubuntu-latest. Check client/server compatibility before use.

   Check the deployment identity with its own kubeconfig. It needs get/create/patch on deployments and services, watch on deployments and list on pods. Allow list on deployments for rollout monitoring. It does not need to read Secret values directly.

3. Commit the two YAML files after review. Push to main to trigger, or run Sheriff API to Vultr on main from Actions. No frontend or ingress is deployed. The API is internal on port 8000. The runner assumes an amd64 node. Each build pushes a commit SHA tag and deploys by digest. Check Vultr storage usage and retain rollback images.

## Verify on the VM

    kubectl -n sheriff-sale rollout status deployment/sheriff-public-api
    kubectl -n sheriff-sale port-forward service/sheriff-public-api 8000:8000

In a second terminal on the VM run

    curl -fsS http://127.0.0.1:8000/api/v1/health
    curl -fsS http://127.0.0.1:8000/api/v1/auctions >/dev/null

Readiness checks calendar access. Test listings and Excel exports separately before launch. If a Secret changes, restart the API deployment to reload its environment.

## Recovery

Check pod events on the VM for missing Secrets or image pull errors. If a previous good revision exists, roll back the deployment on the intended cluster and check readiness. Revert the bad change in Git before deploying again.

    kubectl -n sheriff-sale rollout history deployment/sheriff-public-api
    kubectl -n sheriff-sale rollout undo deployment/sheriff-public-api
    kubectl -n sheriff-sale rollout status deployment/sheriff-public-api

The workflow does not automatically roll back or clean up a failed first deployment.
