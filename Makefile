VERSION := $(shell sed -n 's/^Version: //p' packaging/control)
DEB     := dist/powermeter_$(VERSION)_all.deb
BUILD   := build/root
LIB     := package/usr/lib/powermeter

.PHONY: all test deb install demo clean

all: test deb

test:
	python3 -B -W error::SyntaxWarning tests/test_collector.py
	python3 -B tests/test_settings.py

deb:
	rm -rf build
	mkdir -p $(BUILD)/DEBIAN dist
	cp -r package/. $(BUILD)/
	cp packaging/conffiles packaging/control packaging/preinst packaging/postinst packaging/prerm packaging/postrm $(BUILD)/DEBIAN/
	gzip -9nc packaging/changelog > $(BUILD)/usr/share/doc/powermeter/changelog.gz
	find $(BUILD) -name __pycache__ -prune -exec rm -rf {} +
	find $(BUILD) -type d -exec chmod 755 {} +
	find $(BUILD) -type f -exec chmod 644 {} +
	chmod 755 $(BUILD)/usr/bin/powermeter $(BUILD)/DEBIAN/p*
	dpkg-deb --root-owner-group -b $(BUILD) $(DEB)

install: deb
	sudo apt install ./$(DEB)

# Opens the window with sample data. Needs neither the service nor a battery.
demo:
	mkdir -p build/demo
	python3 -B tests/demo.py build/demo
	STROM_DB=build/demo/verbrauch.db STROM_STATUS=build/demo/status.json python3 -B $(LIB)/gui.py

clean:
	rm -rf build dist
