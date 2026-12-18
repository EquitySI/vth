"""Distributed mode: dispatch compute jobs from the main to its workers (DIST-04, DIST-05).

The main places a job (``placement``), checks that the worker has the datasets and plugin versions
it needs and sends a missing dataset (``readiness``), submits the job (``client``), follows its
heartbeat and progress, then pulls the result bundle, checks its hash and imports it into its own
store (``importer``). The worker serves ``vth serve --node``: it runs only the allow-listed compute
commands of ``rules`` from its paired main, in its own home, each in a child process with a memory
and a time limit (``node_server``, ``job_child``), and keeps results in a bounded spool until the
main takes them. Live trading, accounts, keys, schedules and paper never leave the main, and the
main never opens a worker's store.
"""
