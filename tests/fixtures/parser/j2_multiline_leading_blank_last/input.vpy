module top;
{% for i in range(2): %}
wire a{{ i }};
{%
    x = i
%}
{% endfor %}
wire after;
endmodule
