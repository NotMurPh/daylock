package main

import (
	"bufio"
	"encoding/binary"
	"fmt"
	"os"
)

// exportScene writes the decoded triangles for the GPU baker (daymod/gpubake.py), next to geom.bin:
//   cast.f32   caster triangles, 9 float32 each (3 corners)
//   lmtri.f32  lightmapped triangles, 24 float32 each (3 corners P, 3 normals N, 3 UVs)
//   export.key geom.bin size + mtime they were made from
func exportScene(sc *Scene, geom string) {
	st, err := os.Stat(geom + "/geom.bin")
	if err != nil {
		fmt.Println(err)
		os.Exit(1)
	}
	write := func(name string, fill func(w *bufio.Writer)) {
		f, err := os.Create(geom + "/" + name)
		if err != nil {
			fmt.Println(err)
			os.Exit(1)
		}
		w := bufio.NewWriterSize(f, 16<<20)
		fill(w)
		w.Flush()
		f.Close()
	}
	write("cast.f32", func(w *bufio.Writer) {
		for i := range sc.Cast {
			binary.Write(w, binary.LittleEndian, sc.Cast[i][:])
		}
	})
	write("lmtri.f32", func(w *bufio.Writer) {
		for i := range sc.LmTri {
			t := &sc.LmTri[i]
			for j := 0; j < 3; j++ {
				binary.Write(w, binary.LittleEndian, t.P[j][:])
			}
			for j := 0; j < 3; j++ {
				binary.Write(w, binary.LittleEndian, t.N[j][:])
			}
			for j := 0; j < 3; j++ {
				binary.Write(w, binary.LittleEndian, t.UV[j][:])
			}
		}
	})
	os.WriteFile(geom+"/export.key", []byte(fmt.Sprintf("%d %d", st.Size(), st.ModTime().UnixNano())), 0o644)
	fmt.Printf("exported %d casters, %d lightmapped triangles\n", len(sc.Cast), len(sc.LmTri))
}
