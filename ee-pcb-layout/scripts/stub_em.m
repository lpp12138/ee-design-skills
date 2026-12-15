% Two-port shielded strip with an optional cylindrical PEC stub. Units mm.
pkg load csxcad;
pkg load openems;
args = argv();
depth = str2double(args{1});
step = str2double(args{2});
er = str2double(args{3});
source_port = str2double(args{4});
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
[csx, a] = AddLumpedPort(csx, 5, 1, 50, [-1.2 -0.15 0.2], [-1.2 0.15 0], [0 0 1], source_port == 1);
[csx, b] = AddLumpedPort(csx, 5, 2, 50, [1.2 -0.15 0.2], [1.2 0.15 0], [0 0 1], source_port == 2);
WriteOpenEMS('model.xml', fdtd, csx);
assert(system('openEMS model.xml --numThreads=2') == 0);
freq = linspace(15e9, 31e9, 321);
a = calcPort(a, '.', freq, 'RefImpedance', 50);
b = calcPort(b, '.', freq, 'RefImpedance', 50);
if source_port == 2
  [a, b] = deal(b, a);
endif
reflection = a.uf.ref ./ a.uf.inc;
transmission = b.uf.ref ./ a.uf.inc;
residual = b.uf.inc ./ a.uf.inc;
fid = fopen('sweep.dat', 'w');
values = [freq(:), real(reflection(:)), imag(reflection(:)), real(transmission(:)), ...
          imag(transmission(:)), real(residual(:)), imag(residual(:))];
fprintf(fid, '%.15g %.15g %.15g %.15g %.15g %.15g %.15g\n', values.');
fclose(fid);
