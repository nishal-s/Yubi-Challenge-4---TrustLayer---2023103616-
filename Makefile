.PHONY: run stop test seed benchmark eval

run:
	docker compose up -d --build
	@echo "TRUSTLAYER running: Frontend http://localhost:3000 | Backend API http://localhost:8000/docs"

stop:
	docker compose down

test:
	cd backend && pytest -v

seed:
	cd backend && python ../scripts/seed_database.py --limit 40

eval:
	cd backend && python ../scripts/run_evaluation.py

benchmark:
	cd backend && locust -f ../benchmarks/locustfile.py --headless -u 20 -r 5 -t 20s --host http://localhost:8000
