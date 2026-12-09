# kindred-backend

Kindred Backend API service — FastAPI + Python

## Pipeline
Automated 4-stage CloudBees release pipeline:
- Unit Tests
- Security Scan (SAST)
- Build Verification  
- Deploy to Staging

Triggered automatically on push to `main` and `feature/**` branches.

