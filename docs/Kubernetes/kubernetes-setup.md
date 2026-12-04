# Minikube and Kubernetes Setup

## 1. Objective

Install Minikube and kubectl, create a local Kubernetes cluster, and deploy a simple test application to understand Kubernetes clusters and pods.

## 2. Installation

### Install kubectl

kubectl is the command-line tool used to interact with Kubernetes clusters.

Verify the installation:

```bash
kubectl version --client
```

### Install Minikube

Minikube allows us to run a local Kubernetes cluster on our machine.

Verify the installation:

```bash
minikube version
```

## 3. Start a Kubernetes Cluster

Start the local cluster:

```bash
minikube start --driver=docker
```

Check the cluster status:

```bash
minikube status
```

Display the available nodes:

```bash
kubectl get nodes
```

A Kubernetes cluster consists of a control plane, which manages the cluster, and worker nodes, which run applications. In a basic Minikube setup, these components run locally, usually on a single node.

## 4. Deploy a Test Application

Create an Nginx deployment:

```bash
kubectl create deployment nginx --image=nginx
```

A Deployment manages application Pods and ensures that the desired number of replicas is running.

## 5. Verify Pods

List the Pods:

```bash
kubectl get pods
```

Check the deployment:

```bash
kubectl get deployments
```

The Nginx Pod should eventually reach the `Running` status.

A Pod is the smallest deployable unit in Kubernetes. It contains one or more containers that share network and storage resources.

## 6. Useful Commands

| Command                           | Description |
| `minikube start`                  | Start the local cluster |
| `minikube status`                 | Check cluster status |
| `minikube stop`                   | Stop the cluster |
| `kubectl get nodes`               | List cluster nodes |
| `kubectl get pods`                | List Pods |
| `kubectl get deployments`         | List deployments |
| `kubectl describe pod <pod-name>` | Inspect a Pod |
| `kubectl delete deployment nginx` | Delete the Nginx deployment |

## 7. Conclusion

Minikube and kubectl provide a simple environment for learning Kubernetes locally. A local cluster was started, and an Nginx application was deployed to understand the relationship between clusters, nodes, deployments, and Pods.