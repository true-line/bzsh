setopt extendedglob multibyte
print "ZV $ZSH_VERSION $LC_ALL ${#${:-é}} $(sw_vers -productVersion)"
integer i a
for cls in alpha alnum blank cntrl digit graph lower print punct space upper xdigit IDENT WORD; do
  p="[[:$cls:]]"; a=-1; out=
  for ((i=128;i<=0x323b0;i++)); do
    (( i>=0xd800 && i<0xe000 )) && continue
    c=${(#)i}
    if [[ $c = $~p ]]; then ((a<0)) && a=i; elif ((a>=0)); then out+=" $a-$((i-1))"; a=-1; fi
  done
  ((a>=0)) && out+=" $a-$((i-1))"
  print "ZC $cls$out"
done
