"""Process and task-queue boundaries with no carrier."""

import subprocess

from celery import Celery

app = Celery("billing")


@app.task
def reconcile(order_id):
    return order_id


def kick_off(order_id):
    reconcile.delay(order_id)
    reconcile.apply_async(args=[order_id])


def run_report():
    subprocess.run(["./report.sh"], check=True)
