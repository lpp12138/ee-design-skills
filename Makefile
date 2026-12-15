SKILLS_HOME ?= $(if $(CODEX_HOME),$(CODEX_HOME),$(HOME)/.codex)/skills
.PHONY: install clean test
install:
	@mkdir -p "$(SKILLS_HOME)"
	@set -e; for d in ee-*; do \
		dst="$(SKILLS_HOME)/$$d"; \
		if test -L "$$dst"; then ln -sfn "$(CURDIR)/$$d" "$$dst"; \
		elif test -e "$$dst"; then echo "Existing directory retained: $$dst"; \
		else ln -s "$(CURDIR)/$$d" "$$dst"; fi; done
test:
	python3 test.py
clean:
	rm -rf __pycache__ ee-*/scripts/__pycache__ .pytest_cache
