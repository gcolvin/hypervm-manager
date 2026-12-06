# The reference AIM as a container: what the old node manager ran per slot.
#
#   docker build -t reference-aim -f aim/Dockerfile .      (from the repository root)
#   docker run --rm -p 9000:4000 reference-aim
#
# The node talks to port 4000 inside the container (COMPAT.md 8.1).  The
# labels are the ones the node reads (COMPAT.md 8.1); change the royalty
# address to yours or drop the two royalty labels.
FROM python:3.12-slim
LABEL description="The reference AIM for hypervm-manager: a manifest, cost queries, results." \
      royalty_fee="100" \
      royalty_addresses="[{\"driver\": \"ethereum\", \"network\": \"mainnet\", \"address\": \"0x0000000000000000000000000000000000000000\"}]" \
      passive_receipts="{\"uri\": \"/passive_receipts\", \"period\": 86400}"
COPY aim/reference_aim.py /aim/reference_aim.py
EXPOSE 4000
USER nobody
CMD ["python3", "/aim/reference_aim.py", "4000"]
