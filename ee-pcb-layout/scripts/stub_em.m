% Two-port shielded strip with an optional cylindrical PEC stub. Units mm.
pkg load csxcad;
pkg load openems;
args = argv();
depth = str2double(args{1});
step = str2double(args{2});
er = str2double(args{3});
fdtd = InitFDTD('NrTS', 80000, 'EndCriteria', 1e-5);
fdtd = SetGaussExcite(fdtd, 23e9, 12e9);
fdtd = SetBoundaryCond(fdtd, repmat({'PEC'}, 1, 6));
csx = InitCSX();
mesh.x = -1.6:step:1.6;
mesh.y = -1:step:1;
mesh.z = -1.8:step:0.2;
csx = DefineRectGrid(csx, 1e-3, mesh);
csx = AddMaterial(csx, 'fill');
csx = SetMaterialProperty(csx, 'fill', 'Epsilon', er);
csx = AddBox(csx, 'fill', 1, [-1.6 -1 -1.8], [1.6 1 0.2]);
csx = AddMetal(csx, 'signal');
csx = AddBox(csx, 'signal', 10, [-1.2 -0.15 0], [1.2 0.15 0]);
if depth > 0
  csx = AddCylinder(csx, 'signal', 10, [0 0 0], [0 0 -depth], 0.15);
endif
[csx, a] = AddLumpedPort(csx, 5, 1, 50, [-1.2 -0.15 0.2], [-1.2 0.15 0], [0 0 1], true);
[csx, b] = AddLumpedPort(csx, 5, 2, 50, [1.2 -0.15 0.2], [1.2 0.15 0], [0 0 1], false);
WriteOpenEMS('model.xml', fdtd, csx);
assert(system('openEMS model.xml --numThreads=2') == 0);
freq = linspace(15e9, 31e9, 321);
a = calcPort(a, '.', freq, 'RefImpedance', 50);
b = calcPort(b, '.', freq, 'RefImpedance', 50);
s11 = a.uf.ref ./ a.uf.inc;
s21 = b.uf.ref ./ a.uf.inc;
fid = fopen('sweep.dat', 'w');
fprintf(fid, '%.12g %.12g %.12g %.12g %.12g\n', [freq(:), real(s11(:)), imag(s11(:)), real(s21(:)), imag(s21(:))].');
fclose(fid);
