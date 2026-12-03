module top;
{% for i in range(2): %}
{%     for _j in range(i):
        pass
    else: %}
wire e{{ i }};
{%     endfor %}
wire m{{ i }};
{% endfor %}
endmodule
