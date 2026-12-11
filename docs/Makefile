# make         build model.pdf from model.tex (pdfLaTeX, via latexmk)
# make clean   remove the intermediate files

model.pdf: model.tex
	latexmk -pdf -interaction=nonstopmode -halt-on-error -outdir=build model.tex
	cp build/model.pdf $@

.PHONY: clean
clean:
	rm -rf build
