setopt extendedglob multibyte
print "ZV $ZSH_VERSION $LC_ALL ${#${:-é}}"
integer i
low= up=
for ((i=128;i<=0x1ffff;i++)); do
  (( i>=0xd800 && i<0xe000 )) && continue
  c=${(#)i} l=${(L)c} u=${(U)c}
  [[ $l != $c ]] && low+=" $i:$((#l))"
  [[ $u != $c ]] && up+=" $i:$((#u))"
done
print "ZC low$low"
print "ZC up$up"
